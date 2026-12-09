"""Write the 518-row submission file.

From the repository root:

    python3 -m src.submit
    python3 -m src.submit --check

The run calls no model. It reads `dataset/` and writes `output.csv`.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from src.dictionary import DELETION_STATUSES
from src.ingest import DEFAULT_DATASET, REPO_ROOT, display_path, read_csv
from src.planner import STEP_FIELDS, ordered_steps
from src.policy import audit_cases

DEFAULT_OUTPUT = REPO_ROOT / "output.csv"
OUTPUT_COLUMNS = ("case_id", "deletion_status", "steps_json")

ALLOWED = {
    ("FINDING", "REPORT_REMAINING_RECORD", "PRESENT"),
    ("FINDING", "REPORT_EXPOSED_PII", "PRESENT"),
    ("FINDING", "REPORT_ACTIVE_DATA_FLOW", "ACTIVE"),
    ("FINDING", "REPORT_RESTORE_RISK", "ACTIVE"),
    ("REMEDIATION", "DISABLE_DATA_FLOW", "DISABLED"),
    ("REMEDIATION", "BLOCK_RESTORE", "BLOCKED"),
    ("REMEDIATION", "DELETE_RECORD", "ABSENT"),
    ("REMEDIATION", "REDACT_RECORD", "REDACTED"),
    ("REMEDIATION", "ANONYMIZE_RECORD", "ANONYMIZED"),
    ("VERIFICATION", "VERIFY_RECORD_ABSENT", "ABSENT"),
    ("VERIFICATION", "VERIFY_RECORD_PRESENT", "PRESENT"),
    ("VERIFICATION", "VERIFY_RECORD_REDACTED", "REDACTED"),
    ("VERIFICATION", "VERIFY_RECORD_ANONYMIZED", "ANONYMIZED"),
    ("VERIFICATION", "VERIFY_DATA_FLOW_DISABLED", "DISABLED"),
    ("VERIFICATION", "VERIFY_RESTORE_BLOCKED", "BLOCKED"),
}
PHASE_RANK = {"FINDING": 0, "REMEDIATION": 1, "VERIFICATION": 2}


class SubmitError(Exception):
    pass


def plan_rows(dataset: Path) -> list[dict[str, str]]:
    """One output row per deletion request, sorted by `case_id` as text."""
    wanted = [row["case_id"] for row in read_csv(dataset / "deletion_requests.csv")]
    planned = {
        audit.case_id: audit for audit in audit_cases(dataset, sample_only=False)
    }
    missing = [case_id for case_id in wanted if case_id not in planned]
    if missing:
        raise SubmitError(f"missing plans for {missing[:5]}")
    rows: list[dict[str, str]] = []
    for case_id in sorted(wanted):
        audit = planned[case_id]
        steps = ordered_steps(audit)
        rows.append(
            {
                "case_id": case_id,
                "deletion_status": audit.deletion_status,
                "steps_json": json.dumps(
                    steps,
                    ensure_ascii=True,
                    separators=(",", ":"),
                ),
            }
        )
    return rows


def write_output(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def load_output(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        header = tuple(reader.fieldnames or ())
        if header != OUTPUT_COLUMNS:
            raise SubmitError(f"columns {header}")
        return list(reader)


def validate_output(dataset: Path, rows: list[dict[str, str]]) -> list[str]:
    """Return contract errors. An empty list means the file is submittable."""
    errors: list[str] = []
    wanted = [row["case_id"] for row in read_csv(dataset / "deletion_requests.csv")]
    got = [row["case_id"] for row in rows]
    if got != sorted(wanted):
        errors.append(
            f"case_id sequence {len(got)} rows, expected {len(wanted)} sorted ids"
        )
    files = {
        row["file_id"]: row["captured_at"]
        for row in read_csv(dataset / "evidence_files.csv")
    }
    activities = {
        row["activity_id"]: row["event_time"]
        for row in read_csv(dataset / "system_activity.csv")
    }
    audits = {
        row["audit_id"]: row["event_time"]
        for row in read_csv(dataset / "user_audit_log.csv")
    }
    requests = {
        row["case_id"]: row["audit_at"]
        for row in read_csv(dataset / "deletion_requests.csv")
    }
    for row in rows:
        status = row["deletion_status"]
        if status not in DELETION_STATUSES:
            errors.append(f"{row['case_id']} status {status}")
            continue
        try:
            steps = json.loads(row["steps_json"])
        except json.JSONDecodeError as exc:
            errors.append(f"{row['case_id']} steps_json {exc}")
            continue
        if status == "NOT_APPLICABLE" and steps:
            errors.append(f"{row['case_id']} NOT_APPLICABLE has steps")
        if status == "COMPLETE" and any(step["phase"] != "VERIFICATION" for step in steps):
            errors.append(f"{row['case_id']} COMPLETE has a non-verification step")
        previous = -1
        for index, step in enumerate(steps, start=1):
            if list(step) != list(STEP_FIELDS):
                errors.append(f"{row['case_id']} step {index} fields {list(step)}")
                break
            if step["step_no"] != index:
                errors.append(f"{row['case_id']} step_no {step['step_no']}")
            pair = (step["phase"], step["operation"], step["state"])
            if pair not in ALLOWED:
                errors.append(f"{row['case_id']} pair {pair}")
            rank = PHASE_RANK[step["phase"]]
            if rank < previous:
                errors.append(f"{row['case_id']} phase order at {index}")
            previous = rank
            evidence = step["evidence_id"]
            audit_at = requests[row["case_id"]]
            if status == "COMPLETE" and not evidence:
                errors.append(f"{row['case_id']} empty evidence on {step['resource_id']}")
            if status == "INCOMPLETE" and step["phase"] == "FINDING" and not evidence:
                errors.append(f"{row['case_id']} finding without evidence {step['resource_id']}")
            if status == "INCOMPLETE" and step["phase"] != "FINDING" and evidence:
                errors.append(f"{row['case_id']} future step cites {evidence}")
            if not evidence:
                continue
            if evidence in files:
                if files[evidence] > audit_at:
                    errors.append(f"{row['case_id']} cites late {evidence}")
            elif evidence in activities:
                if activities[evidence] > audit_at:
                    errors.append(f"{row['case_id']} cites late {evidence}")
            elif evidence in audits:
                if audits[evidence] > audit_at:
                    errors.append(f"{row['case_id']} cites late {evidence}")
            else:
                errors.append(f"{row['case_id']} unknown evidence {evidence}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write output.csv for all 518 requests.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate the written output.csv without planning again.",
    )
    args = parser.parse_args(argv)
    dataset = args.dataset.resolve()
    output = args.output.resolve()
    try:
        if args.check:
            if not output.is_file():
                raise SubmitError(f"missing {output}")
            rows = load_output(output)
        else:
            rows = plan_rows(dataset)
            write_output(output, rows)
            print(f"Wrote {display_path(output)}")
        errors = validate_output(dataset, rows)
    except SubmitError as exc:
        print(exc)
        return 1
    print(f"Rows: {len(rows)}")
    if errors:
        print("\n".join(errors[:30]))
        print(f"Contract errors: {len(errors)}")
        return 1
    print("output.csv matches the submission contract")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
