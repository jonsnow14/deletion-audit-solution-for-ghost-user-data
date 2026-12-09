"""Sort and number candidate steps, then compare them with the sample answers.

From the repository root:

    python3 -m src.planner
    python3 -m src.planner --check
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.ingest import DEFAULT_DATASET, REPO_ROOT, display_path, read_csv
from src.link import UNEVIDENCED_AUDIT_RECORDS
from src.policy import PHASE_RANK, CaseAudit, audit_cases

DEFAULT_REPORT = REPO_ROOT / "data" / "plan_report.md"

STEP_FIELDS = (
    "step_no",
    "phase",
    "system_id",
    "resource_id",
    "operation",
    "state",
    "evidence_id",
)

OPERATION_RANK = {
    "REPORT_REMAINING_RECORD": 0,
    "REPORT_EXPOSED_PII": 1,
    "REPORT_ACTIVE_DATA_FLOW": 2,
    "REPORT_RESTORE_RISK": 3,
    "DISABLE_DATA_FLOW": 0,
    "BLOCK_RESTORE": 1,
    "DELETE_RECORD": 2,
    "REDACT_RECORD": 3,
    "ANONYMIZE_RECORD": 4,
    "VERIFY_RECORD_ABSENT": 0,
    "VERIFY_RECORD_PRESENT": 1,
    "VERIFY_RECORD_REDACTED": 2,
    "VERIFY_RECORD_ANONYMIZED": 3,
    "VERIFY_DATA_FLOW_DISABLED": 4,
    "VERIFY_RESTORE_BLOCKED": 5,
}


class PlanError(Exception):
    pass


def ordered_steps(audit: CaseAudit) -> list[dict[str, object]]:
    """Phase, then operation rank, then system_id, then resource_id as strings."""
    ranked = sorted(
        audit.steps,
        key=lambda step: (
            PHASE_RANK[step.phase],
            OPERATION_RANK[step.operation],
            step.system_id,
            step.resource_id,
        ),
    )
    rows: list[dict[str, object]] = []
    for number, step in enumerate(ranked, start=1):
        rows.append(
            {
                "step_no": number,
                "phase": step.phase,
                "system_id": step.system_id,
                "resource_id": step.resource_id,
                "operation": step.operation,
                "state": step.state,
                "evidence_id": step.evidence_id,
            }
        )
    return rows


def canonical_steps(steps: list[dict[str, object]]) -> list[dict[str, object]]:
    return [{field: step[field] for field in STEP_FIELDS} for step in steps]


def load_sample_answers(dataset: Path) -> dict[str, dict[str, object]]:
    answers: dict[str, dict[str, object]] = {}
    for row in read_csv(dataset / "sample_output.csv"):
        steps = json.loads(row["steps_json"])
        answers[row["case_id"]] = {
            "deletion_status": row["deletion_status"],
            "steps": canonical_steps(steps),
        }
    return answers


def _without_unevidenced(steps: list[dict[str, object]]) -> list[dict[str, object]]:
    kept = [
        step
        for step in steps
        if step["resource_id"] not in UNEVIDENCED_AUDIT_RECORDS
    ]
    return [
        {**step, "step_no": number}
        for number, step in enumerate(kept, start=1)
    ]


def compare_answers(
    planned: dict[str, dict[str, object]],
    answers: dict[str, dict[str, object]],
    *,
    ignore_unevidenced: bool = False,
) -> dict[str, list[str]]:
    """Diff parsed steps. Key order is ignored. Array order is not."""
    diffs: dict[str, list[str]] = {}
    for case_id in sorted(answers):
        expected = answers[case_id]
        got = planned.get(case_id)
        problems: list[str] = []
        if got is None:
            diffs[case_id] = ["missing case"]
            continue
        if got["deletion_status"] != expected["deletion_status"]:
            problems.append(
                f"status {got['deletion_status']}!={expected['deletion_status']}"
            )
        got_steps = list(got["steps"])  # type: ignore[arg-type]
        want_steps = list(expected["steps"])  # type: ignore[arg-type]
        if ignore_unevidenced:
            got_steps = _without_unevidenced(got_steps)
            want_steps = _without_unevidenced(want_steps)
        if got_steps != want_steps:
            limit = max(len(got_steps), len(want_steps))
            for index in range(limit):
                if index >= len(got_steps):
                    problems.append(f"missing {want_steps[index]}")
                    continue
                if index >= len(want_steps):
                    problems.append(f"extra {got_steps[index]}")
                    continue
                if got_steps[index] != want_steps[index]:
                    problems.append(
                        f"step {index + 1}: {got_steps[index]} != {want_steps[index]}"
                    )
        if problems:
            diffs[case_id] = problems
    return diffs


def plan_sample(dataset: Path) -> dict[str, dict[str, object]]:
    planned: dict[str, dict[str, object]] = {}
    for audit in audit_cases(dataset, sample_only=True):
        planned[audit.case_id] = {
            "deletion_status": audit.deletion_status,
            "steps": ordered_steps(audit),
        }
    return planned


def render_report(
    planned: dict[str, dict[str, object]],
    answers: dict[str, dict[str, object]],
) -> str:
    diffs = compare_answers(planned, answers)
    covered = compare_answers(planned, answers, ignore_unevidenced=True)
    lines = [
        "# Plan report",
        "",
        "Generated by `python3 -m src.planner`. Do not edit by hand.",
        "`tests/test_milestone5.py` fails if a fresh run would change this file.",
        "",
        f"Sample cases: {len(planned)}.",
        f"Exact mismatches: {len(diffs)}.",
        f"Mismatches after dropping unevidenced audits: {len(covered)}.",
        "",
        "| case_id | status | steps | mismatch |",
        "| --- | --- | --- | --- |",
    ]
    for case_id in sorted(planned):
        item = planned[case_id]
        flag = "yes" if case_id in diffs else ""
        lines.append(
            f"| {case_id} | {item['deletion_status']} | {len(item['steps'])} | {flag} |"
        )
    if diffs:
        lines.extend(["", "## Mismatches", ""])
        for case_id in sorted(diffs):
            lines.append(f"### {case_id}")
            lines.append("")
            for problem in diffs[case_id]:
                lines.append(f"- {problem}")
            lines.append("")
    else:
        lines.extend(["", "No exact mismatches.", ""])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sort and cite sample steps.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Compare the committed plan report without writing it.",
    )
    args = parser.parse_args(argv)
    dataset = args.dataset.resolve()
    report_path = args.report.resolve()
    try:
        planned = plan_sample(dataset)
        answers = load_sample_answers(dataset)
        report = render_report(planned, answers)
    except PlanError as exc:
        print(exc)
        return 1
    if args.check:
        committed = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
        if committed != report:
            print(f"{display_path(report_path)} does not match a fresh plan report")
            return 1
        print(f"Plan report matches {display_path(report_path)}")
        print(f"Sample cases: {len(planned)}")
        return 0
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8", newline="\n")
    mismatches = report.count("\n### case_")
    print(f"Wrote {display_path(report_path)}")
    print(f"Sample cases: {len(planned)}")
    print(f"Exact mismatches: {mismatches}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
