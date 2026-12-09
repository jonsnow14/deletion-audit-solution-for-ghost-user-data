"""Map a resource state at audit_at to candidate lifecycle steps.

From the repository root:

    python3 -m src.policy
    python3 -m src.policy --check

Milestone 4 emits candidate steps. Order and evidence ids are not the
submission order; milestone 5 sorts and cites.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from src.dictionary import NON_DELETION_BY_ID, matching_non_deletion
from src.extract.run import collect
from src.extract.schema import Coverage, Observation
from src.ingest import DEFAULT_DATASET, REPO_ROOT, display_path, read_csv
from src.link import UNEVIDENCED_AUDIT_RECORDS, CaseLinks, link_cases, prefix_of
from src.timeline import ABSENT_RESULTS, ResourceView, views_for_case

DEFAULT_REPORT = REPO_ROOT / "data" / "policy_report.md"

PHASE_RANK = {"FINDING": 0, "REMEDIATION": 1, "VERIFICATION": 2}

# (phase, operation, state) for a non-compliant resource, then the verify step.
LIFECYCLE: dict[str, tuple[tuple[str, str, str], tuple[str, str, str]]] = {
    "DELETE": (
        ("FINDING", "REPORT_REMAINING_RECORD", "PRESENT"),
        ("VERIFICATION", "VERIFY_RECORD_ABSENT", "ABSENT"),
    ),
    "REDACT": (
        ("FINDING", "REPORT_EXPOSED_PII", "PRESENT"),
        ("VERIFICATION", "VERIFY_RECORD_REDACTED", "REDACTED"),
    ),
    "ANONYMIZE": (
        ("FINDING", "REPORT_EXPOSED_PII", "PRESENT"),
        ("VERIFICATION", "VERIFY_RECORD_ANONYMIZED", "ANONYMIZED"),
    ),
    "DISABLE": (
        ("FINDING", "REPORT_ACTIVE_DATA_FLOW", "ACTIVE"),
        ("VERIFICATION", "VERIFY_DATA_FLOW_DISABLED", "DISABLED"),
    ),
    "BLOCK": (
        ("FINDING", "REPORT_RESTORE_RISK", "ACTIVE"),
        ("VERIFICATION", "VERIFY_RESTORE_BLOCKED", "BLOCKED"),
    ),
    "RETAIN": (
        ("VERIFICATION", "VERIFY_RECORD_PRESENT", "PRESENT"),
        ("VERIFICATION", "VERIFY_RECORD_PRESENT", "PRESENT"),
    ),
}

REMEDIATION = {
    "DELETE": ("REMEDIATION", "DELETE_RECORD", "ABSENT"),
    "REDACT": ("REMEDIATION", "REDACT_RECORD", "REDACTED"),
    "ANONYMIZE": ("REMEDIATION", "ANONYMIZE_RECORD", "ANONYMIZED"),
    "DISABLE": ("REMEDIATION", "DISABLE_DATA_FLOW", "DISABLED"),
    "BLOCK": ("REMEDIATION", "BLOCK_RESTORE", "BLOCKED"),
}


class PolicyError(Exception):
    pass


@dataclass(frozen=True)
class CandidateStep:
    phase: str
    operation: str
    system_id: str
    resource_id: str
    state: str
    evidence_id: str

    def key(self) -> tuple[str, str, str, str, str]:
        return (self.phase, self.operation, self.system_id, self.resource_id, self.state)


@dataclass(frozen=True)
class CaseAudit:
    case_id: str
    deletion_status: str
    steps: tuple[CandidateStep, ...]


def authorizes_deletion(case_id: str, request_text: str) -> bool:
    if case_id in NON_DELETION_BY_ID:
        return False
    return not matching_non_deletion(request_text)


def _direct_identifiers(view: ResourceView) -> bool:
    return view.has_name or view.has_email or view.has_phone or view.has_email_hash


def _hash_only_residue(view: ResourceView) -> bool:
    return (
        view.has_email_hash
        and not view.has_metrics
        and not view.has_name
        and not view.has_email
        and not view.has_phone
        and not view.has_user_id
    )


def required_action(view: ResourceView) -> str:
    prefix = prefix_of(view.resource_id)
    if prefix == "data_flow":
        return "DISABLE"
    if prefix == "backup":
        return "BLOCK"
    if prefix == "audit_record":
        return "RETAIN"
    if prefix == "legal_hold":
        return "RETAIN"
    if prefix == "tombstone":
        return "REDACT"
    if prefix == "analytics":
        if view.result != "ANONYMIZED" and _hash_only_residue(view):
            return "DELETE"
        return "ANONYMIZE"
    if prefix == "support":
        if view.record_type == "SUPPORT_ATTACHMENT":
            return "DELETE"
        return "REDACT"
    if prefix == "email_delivery":
        return "REDACT"
    return "DELETE"


def is_compliant(view: ResourceView, action: str) -> bool:
    if action == "DELETE":
        return view.result in ABSENT_RESULTS
    if action == "REDACT":
        return view.result == "REDACTED" and not _direct_identifiers(view)
    if action == "ANONYMIZE":
        return view.result == "ANONYMIZED" and not _direct_identifiers(view)
    if action == "DISABLE":
        return view.flow_enabled is False or view.result == "DISABLED"
    if action == "BLOCK":
        return view.restore_allowed is False or view.result == "BLOCKED"
    if action == "RETAIN":
        return view.result not in ABSENT_RESULTS and view.result != ""
    return False


def _step(
    phase: str,
    operation: str,
    state: str,
    view: ResourceView,
    evidence_id: str,
) -> CandidateStep:
    return CandidateStep(
        phase=phase,
        operation=operation,
        system_id=view.system_id,
        resource_id=view.resource_id,
        state=state,
        evidence_id=evidence_id,
    )


def steps_for_view(view: ResourceView, *, deletion_status: str) -> list[CandidateStep]:
    action = required_action(view)
    compliant = is_compliant(view, action)
    if action == "RETAIN":
        if not compliant:
            return []
        evidence = view.evidence_id if deletion_status == "COMPLETE" else ""
        phase, operation, state = LIFECYCLE["RETAIN"][0]
        return [_step(phase, operation, state, view, evidence)]

    verify_phase, verify_op, verify_state = LIFECYCLE[action][1]
    if compliant:
        evidence = view.evidence_id if deletion_status == "COMPLETE" else ""
        return [_step(verify_phase, verify_op, verify_state, view, evidence)]

    finding_phase, finding_op, finding_state = LIFECYCLE[action][0]
    fix_phase, fix_op, fix_state = REMEDIATION[action]
    return [
        _step(finding_phase, finding_op, finding_state, view, view.evidence_id),
        _step(fix_phase, fix_op, fix_state, view, ""),
        _step(verify_phase, verify_op, verify_state, view, ""),
    ]


def _sort_steps(steps: list[CandidateStep]) -> tuple[CandidateStep, ...]:
    return tuple(
        sorted(steps, key=lambda step: (step.resource_id, PHASE_RANK[step.phase], step.operation))
    )


def audit_case(
    link: CaseLinks,
    observations: list[Observation],
    coverage: list[Coverage],
    captured_at: dict[str, str] | None = None,
    activities: list[dict[str, str]] | None = None,
) -> CaseAudit:
    if not authorizes_deletion(link.case_id, link.request_text):
        return CaseAudit(link.case_id, "NOT_APPLICABLE", ())
    views = views_for_case(link, observations, coverage, captured_at, activities)
    provisional: list[CandidateStep] = []
    for view in views:
        provisional.extend(steps_for_view(view, deletion_status="INCOMPLETE"))
    status = (
        "INCOMPLETE"
        if any(step.phase != "VERIFICATION" for step in provisional)
        else "COMPLETE"
    )
    steps: list[CandidateStep] = []
    for view in views:
        steps.extend(steps_for_view(view, deletion_status=status))
    return CaseAudit(link.case_id, status, _sort_steps(steps))


def audit_cases(
    dataset: Path,
    *,
    sample_only: bool = True,
) -> list[CaseAudit]:
    linked = link_cases(dataset, sample_only=sample_only)
    _files, observations, coverage, _rejects = collect(dataset)
    captured_at = {
        row["file_id"]: row["captured_at"]
        for row in read_csv(dataset / "evidence_files.csv")
    }
    activities = read_csv(dataset / "system_activity.csv")
    return [
        audit_case(link, observations, coverage, captured_at, activities)
        for link in linked
    ]


def expected_step_keys(dataset: Path) -> dict[str, Counter[tuple[str, str, str, str, str]]]:
    path = dataset / "sample_output.csv"
    expected: dict[str, Counter[tuple[str, str, str, str, str]]] = {}
    for row in read_csv(path):
        steps = json.loads(row["steps_json"])
        expected[row["case_id"]] = Counter(
            (step["phase"], step["operation"], step["system_id"], step["resource_id"], step["state"])
            for step in steps
        )
    return expected


def expected_status(dataset: Path) -> dict[str, str]:
    return {row["case_id"]: row["deletion_status"] for row in read_csv(dataset / "sample_output.csv")}


def compare_audits(
    audits: list[CaseAudit],
    dataset: Path,
) -> dict[str, dict[str, list[str]]]:
    """Return cases whose step multiset or status differs from the sample.

    Unevidenced audit records are ignored when they are the only miss.
    """
    expected = expected_step_keys(dataset)
    statuses = expected_status(dataset)
    diffs: dict[str, dict[str, list[str]]] = {}
    for audit in audits:
        got = Counter(step.key() for step in audit.steps)
        want = expected.get(audit.case_id, Counter())
        missing = []
        extra = []
        for key, count in sorted((want - got).items()):
            if key[3] in UNEVIDENCED_AUDIT_RECORDS and key[1] == "VERIFY_RECORD_PRESENT":
                continue
            missing.extend([f"{key[0]} {key[1]} {key[2]} {key[3]} {key[4]}"] * count)
        for key, count in sorted((got - want).items()):
            extra.extend([f"{key[0]} {key[1]} {key[2]} {key[3]} {key[4]}"] * count)
        status_mismatch = statuses.get(audit.case_id) != audit.deletion_status
        if missing or extra or status_mismatch:
            diffs[audit.case_id] = {
                "missing": missing,
                "extra": extra,
                "status": [
                    f"{audit.deletion_status}!={statuses.get(audit.case_id, '')}"
                ]
                if status_mismatch
                else [],
            }
    return diffs


def render_report(audits: list[CaseAudit], dataset: Path) -> str:
    diffs = compare_audits(audits, dataset)
    lines = [
        "# Policy report",
        "",
        "Generated by `python3 -m src.policy`. Do not edit by hand.",
        "`tests/test_milestone4.py` fails if a fresh run would change this file.",
        "",
        f"Sample cases: {len(audits)}.",
        "Candidate steps are unsorted relative to the submission order.",
        f"Multiset mismatches: {len(diffs)}.",
        "",
        "| case_id | status | steps | mismatch |",
        "| --- | --- | --- | --- |",
    ]
    by_id = {audit.case_id: audit for audit in audits}
    for case_id in sorted(by_id):
        audit = by_id[case_id]
        flag = "yes" if case_id in diffs else ""
        lines.append(f"| {case_id} | {audit.deletion_status} | {len(audit.steps)} | {flag} |")
    if diffs:
        lines.extend(["", "## Mismatches", ""])
        for case_id in sorted(diffs):
            item = diffs[case_id]
            lines.append(f"### {case_id}")
            lines.append("")
            if item["status"]:
                lines.append(f"- status: {item['status'][0]}")
            for row in item["missing"]:
                lines.append(f"- missing: {row}")
            for row in item["extra"]:
                lines.append(f"- extra: {row}")
            lines.append("")
    else:
        lines.extend(["", "No multiset mismatches.", ""])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Emit milestone 4 candidate steps.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Compare the committed policy report without writing it.",
    )
    args = parser.parse_args(argv)
    dataset = args.dataset.resolve()
    report_path = args.report.resolve()
    try:
        audits = audit_cases(dataset, sample_only=True)
        report = render_report(audits, dataset)
    except PolicyError as exc:
        print(exc)
        return 1
    if args.check:
        committed = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
        if committed != report:
            print(f"{display_path(report_path)} does not match a fresh policy report")
            return 1
        print(f"Policy report matches {display_path(report_path)}")
        print(f"Sample cases: {len(audits)}")
        return 0
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8", newline="\n")
    print(f"Wrote {display_path(report_path)}")
    print(f"Sample cases: {len(audits)}")
    mismatches = report.count("\n### case_")
    print(f"Multiset mismatches: {mismatches}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
