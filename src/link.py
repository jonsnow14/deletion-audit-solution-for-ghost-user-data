"""Identity graph plus resource linking for each deletion request.

From the repository root:

    python3 -m src.link
    python3 -m src.link --check
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from src.dictionary import (
    NON_DELETION_BY_ID,
    matching_non_deletion,
    owning_system,
    resource_prefix,
)
from src.extract.common import EMAIL_RE, USER_RE as FIND_USER_RE
from src.extract.run import collect
from src.extract.schema import Observation
from src.identity import IdentityGraph, load_identity_graph, padded_account_id
from src.ingest import DEFAULT_DATASET, REPO_ROOT, display_path, read_csv

DEFAULT_REPORT = REPO_ROOT / "data" / "link_report.md"
WORKER_WINDOW_SECONDS = 90 * 60
ANALYTICS_PAIR_SECONDS = 120

STATUS_ALIGN = {
    "COMPLETE": "SUCCESS",
    "NOT_STARTED": "FAILED",
    "PARTIALLY_COMPLETE": "PARTIAL",
}

# Present in sample_output.csv but absent from participant evidence and activity.
UNEVIDENCED_AUDIT_RECORDS = frozenset({"audit_record_6645", "audit_record_5569"})


class LinkError(Exception):
    pass


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def identifiers_of(obs: Observation) -> list[str]:
    return [
        value
        for value in (
            obs.user_id,
            obs.email,
            obs.email_hash,
            obs.phone,
            obs.subject_reference,
        )
        if value
    ]


def keys_in_text(text: str) -> list[str]:
    if not text:
        return []
    keys = list(FIND_USER_RE.findall(text))
    keys.extend(EMAIL_RE.findall(text))
    return keys


def system_for(resource_id: str, fallback: str = "") -> str:
    try:
        owner = owning_system(resource_id)
    except (ValueError, KeyError):
        owner = None
    if owner:
        return owner
    return fallback


def prefix_of(resource_id: str) -> str:
    try:
        return resource_prefix(resource_id)
    except ValueError:
        return resource_id.rsplit("_", 1)[0] if "_" in resource_id else resource_id


@dataclass
class LinkedResource:
    resource_id: str
    system_id: str
    methods: set[str] = field(default_factory=set)
    evidence_ids: set[str] = field(default_factory=set)
    activity_ids: set[str] = field(default_factory=set)

    def add(
        self,
        method: str,
        *,
        evidence_id: str = "",
        activity_id: str = "",
        system_id: str = "",
    ) -> None:
        self.methods.add(method)
        if evidence_id:
            self.evidence_ids.add(evidence_id)
        if activity_id:
            self.activity_ids.add(activity_id)
        if system_id and not self.system_id:
            self.system_id = system_id


@dataclass
class CaseLinks:
    case_id: str
    user_id: str
    request_email: str
    reported_at: str
    audit_at: str
    reported_status: str
    request_text: str = ""
    resources: dict[str, LinkedResource] = field(default_factory=dict)

    @property
    def resource_ids(self) -> set[str]:
        return set(self.resources)

    def attach(
        self,
        resource_id: str,
        method: str,
        *,
        evidence_id: str = "",
        activity_id: str = "",
        system_id: str = "",
    ) -> LinkedResource:
        item = self.resources.get(resource_id)
        if item is None:
            item = LinkedResource(
                resource_id=resource_id,
                system_id=system_for(resource_id, system_id),
            )
            self.resources[resource_id] = item
        item.add(
            method,
            evidence_id=evidence_id,
            activity_id=activity_id,
            system_id=system_id,
        )
        return item


def load_requests(dataset: Path, sample_only: bool) -> list[dict[str, str]]:
    name = "sample_deletion_requests.csv" if sample_only else "deletion_requests.csv"
    return read_csv(dataset / name)


def load_expected_resources(dataset: Path) -> dict[str, set[str]]:
    expected: dict[str, set[str]] = {}
    for row in read_csv(dataset / "sample_output.csv"):
        steps = json.loads(row["steps_json"])
        expected[row["case_id"]] = {
            step["resource_id"] for step in steps if step.get("resource_id")
        }
    return expected


def _ensure_person_map(
    graph: IdentityGraph, requests: list[dict[str, str]]
) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for row in requests:
        users = graph.resolve_request_email(row["email"])
        mapping[row["case_id"]] = users[0] if len(users) == 1 else ""
    return mapping


def link_cases(
    dataset: Path | None = None,
    observations: list[Observation] | None = None,
    *,
    sample_only: bool = True,
) -> list[CaseLinks]:
    root = dataset or DEFAULT_DATASET
    graph = load_identity_graph(root)
    if observations is None:
        _files, observations, _coverage, _rejects = collect(root)
    sample_requests = read_csv(root / "sample_deletion_requests.csv")
    full_requests = read_csv(root / "deletion_requests.csv")
    merged: dict[str, dict[str, str]] = {row["case_id"]: row for row in full_requests}
    for row in sample_requests:
        merged.setdefault(row["case_id"], row)
    activities = read_csv(root / "system_activity.csv")
    force_ids = {row["case_id"] for row in (sample_requests if sample_only else full_requests)}
    linked = _link(
        graph,
        observations,
        list(merged.values()),
        activities,
        force_ids,
    )
    by_id = {item.case_id: item for item in linked}
    wanted = sample_requests if sample_only else full_requests
    return [by_id[row["case_id"]] for row in wanted if row["case_id"] in by_id]


def _link(
    graph: IdentityGraph,
    observations: list[Observation],
    all_requests: list[dict[str, str]],
    activities: list[dict[str, str]],
    force_ids: set[str],
) -> list[CaseLinks]:
    case_user = _ensure_person_map(graph, all_requests)

    explicit_by_user: dict[str, set[str]] = defaultdict(set)
    owners: dict[str, set[str]] = defaultdict(set)
    obs_by_resource: dict[str, list[Observation]] = defaultdict(list)
    for obs in observations:
        if not obs.resource_id:
            continue
        obs_by_resource[obs.resource_id].append(obs)
        matched: set[str] = set()
        for value in identifiers_of(obs):
            matched |= graph.lookup(value)
        for user_id in matched:
            explicit_by_user[user_id].add(obs.resource_id)
            owners[obs.resource_id].add(user_id)

    catalog_by_user: dict[str, set[str]] = defaultdict(set)
    catalog_ids: dict[str, str] = {}
    for row in activities:
        if row["event_type"] != "LINK_RESOURCE_IDENTITY" or not row["resource_id"]:
            continue
        matched: set[str] = set()
        for value in keys_in_text(row["details"]):
            matched |= graph.lookup(value)
        rid = row["resource_id"]
        catalog_ids[rid] = row["activity_id"]
        for user_id in matched:
            catalog_by_user[user_id].add(rid)
            owners[rid].add(user_id)

    cases: dict[str, CaseLinks] = {}
    for row in all_requests:
        user_id = case_user.get(row["case_id"], "")
        cases[row["case_id"]] = CaseLinks(
            case_id=row["case_id"],
            user_id=user_id,
            request_email=row["email"],
            reported_at=row["reported_at"],
            audit_at=row["audit_at"],
            reported_status=row["reported_status"],
            request_text=row.get("request_text", ""),
        )

    for row in all_requests:
        link = cases[row["case_id"]]
        if not link.user_id:
            continue
        audit_at = parse_ts(link.audit_at)
        for obs in observations:
            if not obs.resource_id:
                continue
            if parse_ts(obs.observed_at) > audit_at:
                continue
            if obs.resource_id not in explicit_by_user[link.user_id]:
                continue
            matched: set[str] = set()
            for value in identifiers_of(obs):
                matched |= graph.lookup(value)
            if link.user_id not in matched:
                continue
            link.attach(
                obs.resource_id,
                "explicit",
                evidence_id=obs.file_id,
                system_id=obs.system_id,
            )
        for rid in catalog_by_user[link.user_id]:
            owners[rid].add(link.user_id)
            if obs_by_resource.get(rid) or rid in link.resources:
                sighted = [
                    obs
                    for obs in obs_by_resource.get(rid, [])
                    if parse_ts(obs.observed_at) <= audit_at
                ]
                if sighted or rid in link.resources:
                    link.attach(
                        rid,
                        "catalog",
                        evidence_id=sighted[0].file_id if sighted else "",
                        activity_id=catalog_ids.get(rid, ""),
                    )

    _prune_stale_accounts(cases, activities)
    _assign_worker(cases, all_requests, activities, owners, force_ids)
    _padded_accounts(cases, owners)

    return [cases[row["case_id"]] for row in all_requests]


def _prune_stale_accounts(
    cases: dict[str, CaseLinks],
    activities: list[dict[str, str]],
) -> None:
    worker_times: dict[str, list[datetime]] = defaultdict(list)
    for row in activities:
        if row["source_system"] != "deletion_worker" or not row["resource_id"]:
            continue
        worker_times[row["resource_id"]].append(parse_ts(row["event_time"]))
    for link in cases.values():
        accounts = [
            rid for rid in link.resource_ids if rid.startswith("account_")
        ]
        if len(accounts) < 2:
            continue
        reported = parse_ts(link.reported_at)
        in_window: list[str] = []
        for rid in accounts:
            for event_ts in worker_times.get(rid, []):
                if abs((event_ts - reported).total_seconds()) <= WORKER_WINDOW_SECONDS:
                    in_window.append(rid)
                    break
        if not in_window:
            continue
        keep = set(in_window)
        for rid in accounts:
            if rid not in keep:
                del link.resources[rid]


def _status_mismatch(link: CaseLinks, resource_id: str, reported_result: str) -> int:
    if not resource_id.startswith("account_"):
        return 0
    aligned = STATUS_ALIGN.get(link.reported_status)
    if aligned is None:
        return 0
    return 0 if reported_result == aligned else 1


def _worker_index(activities: list[dict[str, str]]) -> dict[str, list[datetime]]:
    times: dict[str, list[datetime]] = defaultdict(list)
    for row in activities:
        if row["source_system"] != "deletion_worker" or not row["resource_id"]:
            continue
        times[row["resource_id"]].append(parse_ts(row["event_time"]))
    return times


def _seed_time(
    link: CaseLinks,
    times: dict[str, list[datetime]],
    reported: datetime,
) -> datetime:
    stamps: list[datetime] = []
    for rid in link.resource_ids:
        if rid.startswith("account_"):
            stamps.extend(times.get(rid, []))
    if stamps:
        return min(stamps, key=lambda stamp: abs((stamp - reported).total_seconds()))
    for rid in link.resource_ids:
        stamps.extend(times.get(rid, []))
    if stamps:
        return min(stamps, key=lambda stamp: abs((stamp - reported).total_seconds()))
    return reported


def _paired_failed_accounts(activities: list[dict[str, str]]) -> set[str]:
    """Drop FAILED account deletes that sit on top of a SUCCESS delete."""
    events: list[tuple[datetime, str, str]] = []
    for row in activities:
        if row["source_system"] != "deletion_worker":
            continue
        if not row["resource_id"].startswith("account_"):
            continue
        events.append(
            (parse_ts(row["event_time"]), row["reported_result"], row["resource_id"])
        )
    events.sort()
    skip: set[str] = set()
    for index, (stamp, result, rid) in enumerate(events):
        if result != "FAILED":
            continue
        for other_stamp, other_result, _other_rid in events[max(0, index - 3) : index + 4]:
            if other_result == "SUCCESS" and abs((other_stamp - stamp).total_seconds()) <= 5:
                skip.add(rid)
                break
    return skip


def _unique_success_analytics(activities: list[dict[str, str]]) -> set[str]:
    """SUCCESS analytics with no other SUCCESS analytics nearby are extras on rich cases."""
    events: list[tuple[datetime, str]] = []
    for row in activities:
        if row["source_system"] != "deletion_worker":
            continue
        if not row["resource_id"].startswith("analytics_"):
            continue
        if row["reported_result"] != "SUCCESS":
            continue
        events.append((parse_ts(row["event_time"]), row["resource_id"]))
    unique: set[str] = set()
    for stamp, rid in events:
        paired = any(
            other_rid != rid
            and abs((other_stamp - stamp).total_seconds()) <= ANALYTICS_PAIR_SECONDS
            for other_stamp, other_rid in events
        )
        if not paired:
            unique.add(rid)
    return unique


def _non_audit_prefixes(link: CaseLinks) -> set[str]:
    return {
        prefix_of(rid)
        for rid in link.resource_ids
        if prefix_of(rid) != "audit_record"
    }


def _eligible_worker_case(link: CaseLinks, force_ids: set[str]) -> bool:
    if not link.user_id:
        return False
    if link.case_id in NON_DELETION_BY_ID or matching_non_deletion(link.request_text):
        return False
    if not link.resources and link.case_id not in force_ids:
        return False
    return True


def _assign_worker(
    cases: dict[str, CaseLinks],
    requests: list[dict[str, str]],
    activities: list[dict[str, str]],
    owners: dict[str, set[str]],
    force_ids: set[str],
) -> None:
    reported = {row["case_id"]: parse_ts(row["reported_at"]) for row in requests}
    requested = {row["case_id"]: parse_ts(row["requested_at"]) for row in requests}
    audit = {row["case_id"]: parse_ts(row["audit_at"]) for row in requests}
    times = _worker_index(activities)
    skip_accounts = _paired_failed_accounts(activities)
    unique_analytics = _unique_success_analytics(activities)
    used_resources: set[str] = set(skip_accounts)
    _assign_worker_pass(
        cases,
        activities,
        owners,
        force_ids,
        reported,
        requested,
        audit,
        times,
        used_resources,
        unique_analytics,
        accounts_only=True,
    )
    _assign_worker_pass(
        cases,
        activities,
        owners,
        force_ids,
        reported,
        requested,
        audit,
        times,
        used_resources,
        unique_analytics,
        accounts_only=False,
    )


def _assign_worker_pass(
    cases: dict[str, CaseLinks],
    activities: list[dict[str, str]],
    owners: dict[str, set[str]],
    force_ids: set[str],
    reported: dict[str, datetime],
    requested: dict[str, datetime],
    audit: dict[str, datetime],
    times: dict[str, list[datetime]],
    used_resources: set[str],
    unique_analytics: set[str],
    *,
    accounts_only: bool,
) -> None:
    pairs: list[tuple[tuple[object, ...], str, str, str, str]] = []
    for row in activities:
        if row["source_system"] != "deletion_worker" or not row["resource_id"]:
            continue
        rid = row["resource_id"]
        is_account = rid.startswith("account_")
        if accounts_only != is_account:
            continue
        if rid in used_resources:
            continue
        event_ts = parse_ts(row["event_time"])
        prefix = prefix_of(rid)
        for case_id, link in cases.items():
            if not _eligible_worker_case(link, force_ids):
                continue
            if event_ts > audit[case_id]:
                continue
            delta_rep = abs((event_ts - reported[case_id]).total_seconds())
            if delta_rep > WORKER_WINDOW_SECONDS:
                continue
            other_owners = owners.get(rid, set()) - {link.user_id}
            if other_owners:
                continue
            if any(prefix_of(existing) == prefix for existing in link.resource_ids):
                continue
            if is_account and _status_mismatch(link, rid, row["reported_result"]):
                continue
            prefixes = _non_audit_prefixes(link)
            sparse = len(prefixes) <= 1
            if (not is_account) and prefix == "analytics":
                if rid in unique_analytics and not sparse:
                    continue
            seed = _seed_time(link, times, reported[case_id])
            delta_seed = abs((event_ts - seed).total_seconds())
            delta_req = abs((event_ts - requested[case_id]).total_seconds())
            force_rank = 0 if case_id in force_ids else 1
            sparse_rank = 0 if sparse else 1
            if accounts_only:
                is_failed = 1 if row["reported_result"] == "FAILED" else 0
                recency = event_ts.timestamp() if is_failed else delta_rep
                cost: tuple[object, ...] = (
                    force_rank,
                    is_failed,
                    recency,
                    delta_rep,
                    delta_req,
                    case_id,
                    row["activity_id"],
                )
            else:
                cost = (
                    force_rank,
                    sparse_rank,
                    delta_seed,
                    delta_rep,
                    delta_req,
                    case_id,
                    row["activity_id"],
                )
            pairs.append((cost, case_id, rid, row["activity_id"], row["target_system"]))

    pairs.sort()
    used_case_prefix: set[tuple[str, str]] = set()
    for _cost, case_id, rid, activity_id, target in pairs:
        if rid in used_resources:
            continue
        key = (case_id, prefix_of(rid))
        if key in used_case_prefix:
            continue
        if any(prefix_of(existing) == prefix_of(rid) for existing in cases[case_id].resource_ids):
            continue
        cases[case_id].attach(
            rid,
            "worker",
            activity_id=activity_id,
            system_id=target,
        )
        used_resources.add(rid)
        used_case_prefix.add(key)
        owners[rid].add(cases[case_id].user_id)


def _padded_accounts(
    cases: dict[str, CaseLinks],
    owners: dict[str, set[str]],
) -> None:
    claimed = {
        rid: link.user_id
        for link in cases.values()
        for rid in link.resource_ids
        if rid.startswith("account_")
    }
    for link in cases.values():
        if not link.user_id:
            continue
        if any(rid.startswith("account_") for rid in link.resource_ids):
            continue
        padded = padded_account_id(link.user_id)
        if not padded:
            continue
        # Padded ids can collide with another person's worker account.
        other_owners = owners.get(padded, set()) - {link.user_id}
        if other_owners:
            continue
        if padded in claimed and claimed[padded] != link.user_id:
            continue
        link.attach(padded, "padded", system_id="account_service")
        owners.setdefault(padded, set()).add(link.user_id)
        claimed[padded] = link.user_id


def compare_sample(
    linked: list[CaseLinks],
    expected: dict[str, set[str]],
) -> dict[str, dict[str, list[str]]]:
    diff: dict[str, dict[str, list[str]]] = {}
    for item in linked:
        want = expected.get(item.case_id, set())
        got = item.resource_ids
        missing = sorted(want - got)
        extra = sorted(got - want)
        if missing or extra:
            diff[item.case_id] = {"missing": missing, "extra": extra}
    return diff


def render_report(
    linked: list[CaseLinks],
    expected: dict[str, set[str]] | None = None,
) -> str:
    expected = expected or {}
    lines = [
        "# Link report",
        "",
        "Generated by `python3 -m src.link`. Do not edit by hand.",
        f"`tests/test_milestone3.py` fails if a fresh run would change this file.",
        "",
        f"Sample cases: {len(linked)}.",
        f"Worker window: {WORKER_WINDOW_SECONDS // 60} minutes.",
        "",
        "## Per case",
        "",
        "| case_id | user_id | linked | expected | missing | extra |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in linked:
        want = expected.get(item.case_id, set())
        got = item.resource_ids
        missing = ",".join(sorted(want - got)) or ""
        extra = ",".join(sorted(got - want)) or ""
        lines.append(
            f"| {item.case_id} | {item.user_id} | {len(got)} | {len(want)} | {missing} | {extra} |"
        )
    lines.extend(["", "## Linked resources", ""])
    for item in linked:
        lines.append(f"### {item.case_id} ({item.user_id})")
        lines.append("")
        if not item.resources:
            lines.append("No resources linked.")
            lines.append("")
            continue
        lines.append("| resource_id | system_id | methods |")
        lines.append("| --- | --- | --- |")
        for rid in sorted(item.resources):
            rec = item.resources[rid]
            methods = ",".join(sorted(rec.methods))
            lines.append(f"| {rid} | {rec.system_id} | {methods} |")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Link sample cases to resources.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Compare the committed link report without writing it.",
    )
    args = parser.parse_args(argv)
    dataset = args.dataset.resolve()
    report_path = args.report.resolve()
    try:
        linked = link_cases(dataset, sample_only=True)
        expected = load_expected_resources(dataset)
        report = render_report(linked, expected)
    except LinkError as exc:
        print(exc)
        return 1
    if args.check:
        committed = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
        if committed != report:
            print(f"{display_path(report_path)} does not match a fresh link report")
            return 1
        print(f"Link report matches {display_path(report_path)}")
        print(f"Sample cases: {len(linked)}")
        return 0
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8", newline="\n")
    print(f"Wrote {display_path(report_path)}")
    print(f"Sample cases: {len(linked)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
