"""Load the nine dataset CSVs into SQLite and record the milestone 1 profile.

Run from the repository root:

    python3 -m src.ingest
    python3 -m src.ingest --check
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

from src.dictionary import (
    ACTIVITY_SYSTEMS_BY_NAME,
    AUDIT_FIELDS,
    CANONICAL_SYSTEM_IDS,
    CSV_COLUMNS,
    DELETION_RULES,
    DELETION_STATUSES,
    EVIDENCE_ORIGINS_BY_NAME,
    EVENT_TYPES,
    FILE_KINDS,
    NON_DELETION_CASES,
    REPORTED_RESULTS,
    REPORTED_STATUSES,
    RESOURCE_PREFIXES_BY_NAME,
    matching_non_deletion,
    resource_prefix,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = REPO_ROOT / "dataset"
DEFAULT_DB = REPO_ROOT / "data" / "warehouse.sqlite"
DEFAULT_PROFILE = REPO_ROOT / "data" / "warehouse_profile.md"

TABLES: tuple[tuple[str, str, str | None], ...] = (
    ("deletion_requests.csv", "deletion_requests", "case_id"),
    ("sample_deletion_requests.csv", "sample_deletion_requests", "case_id"),
    ("sample_output.csv", "sample_output", "case_id"),
    ("user_identities.csv", "user_identities", "user_id"),
    ("user_audit_log.csv", "user_audit_log", "audit_id"),
    ("system_activity.csv", "system_activity", "activity_id"),
    ("deletion_rules.csv", "deletion_rules", "rule_id"),
    ("evidence_files.csv", "evidence_files", "file_id"),
    ("output.csv", "output_template", None),
)


class WarehouseError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("\n".join(errors))


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        header = tuple(reader.fieldnames or ())
        expected = CSV_COLUMNS[path.name]
        if header != expected:
            raise WarehouseError(
                [f"{path.name} columns {header} do not match {expected}"]
            )
        return list(reader)


def read_dataset(dataset: Path) -> dict[str, list[dict[str, str]]]:
    missing = [name for name, _, _ in TABLES if not (dataset / name).is_file()]
    if missing:
        raise WarehouseError([f"missing {dataset / name}" for name in missing])
    return {name: read_csv(dataset / name) for name, _, _ in TABLES}


def _counter_rows(counter: Counter[str]) -> list[tuple[str, int]]:
    return sorted(counter.items(), key=lambda item: (-item[1], item[0]))


_LOG_SYSTEM = re.compile(r'system="([^"]+)"')
_PIPE_SYSTEM = re.compile(r"\|\s*([a-z_]+)\s*\|")


def declared_systems(path: Path) -> set[str]:
    """Canonical system ids named on structured records in a text evidence file."""
    suffix = path.suffix.lower()
    if suffix in {".png", ".pdf"}:
        return set()
    text = path.read_text(encoding="utf-8")
    found: set[str] = set()
    if suffix == ".json":
        data = json.loads(text)
        records = data.get("records") if isinstance(data, dict) else None
        if isinstance(records, list):
            for record in records:
                if isinstance(record, dict) and record.get("system") in CANONICAL_SYSTEM_IDS:
                    found.add(record["system"])
        return found
    for match in _LOG_SYSTEM.finditer(text):
        if match.group(1) in CANONICAL_SYSTEM_IDS:
            found.add(match.group(1))
    for match in _PIPE_SYSTEM.finditer(text):
        if match.group(1) in CANONICAL_SYSTEM_IDS:
            found.add(match.group(1))
    return found


def display_path(path: Path, root: Path | None = None) -> str:
    """Repo-relative path when the file is inside the repo, otherwise the resolved path."""
    base = (root or REPO_ROOT).resolve()
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(base))
    except ValueError:
        return str(resolved)


def collect_errors(dataset: Path, tables: dict[str, list[dict[str, str]]]) -> list[str]:
    errors: list[str] = []

    rules = [
        (
            row["rule_id"],
            row["data_category"],
            row["condition"],
            row["required_action"],
        )
        for row in tables["deletion_rules.csv"]
    ]
    if rules != list(DELETION_RULES):
        errors.append("deletion_rules.csv does not match the frozen rule snapshot")

    for row in tables["system_activity.csv"]:
        if row["event_type"] not in EVENT_TYPES:
            errors.append(f"unknown event_type {row['event_type']}")
        for column in ("source_system", "target_system"):
            if row[column] not in ACTIVITY_SYSTEMS_BY_NAME:
                errors.append(f"unknown {column} {row[column]}")
        if row["reported_result"] not in REPORTED_RESULTS:
            errors.append(f"unknown reported_result {row['reported_result']}")
        try:
            prefix = resource_prefix(row["resource_id"])
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if prefix not in RESOURCE_PREFIXES_BY_NAME:
            errors.append(f"unknown resource prefix {prefix} on {row['resource_id']}")

    for row in tables["user_audit_log.csv"]:
        if row["field_name"] not in AUDIT_FIELDS:
            errors.append(f"unknown audit field {row['field_name']}")

    for name in ("deletion_requests.csv", "sample_deletion_requests.csv"):
        for row in tables[name]:
            if row["reported_status"] not in REPORTED_STATUSES:
                errors.append(f"{row['case_id']} reported_status {row['reported_status']}")

    for row in tables["sample_output.csv"]:
        if row["deletion_status"] not in DELETION_STATUSES:
            errors.append(f"{row['case_id']} deletion_status {row['deletion_status']}")
        try:
            steps = json.loads(row["steps_json"])
        except json.JSONDecodeError as exc:
            errors.append(f"{row['case_id']} steps_json {exc}")
            continue
        if not isinstance(steps, list):
            errors.append(f"{row['case_id']} steps_json is not a list")
            continue
        for step in steps:
            system_id = step.get("system_id", "")
            resource_id = step.get("resource_id", "")
            if system_id not in CANONICAL_SYSTEM_IDS:
                errors.append(
                    f"{row['case_id']} system_id {system_id} is not a canonical system"
                )
            try:
                prefix = resource_prefix(resource_id)
            except ValueError as exc:
                errors.append(f"{row['case_id']} {exc}")
                continue
            spec = RESOURCE_PREFIXES_BY_NAME.get(prefix)
            if spec is None:
                errors.append(
                    f"{row['case_id']} resource_id {resource_id} has no prefix definition"
                )
                continue
            if spec.system_id != system_id:
                errors.append(
                    f"{row['case_id']} {resource_id} is defined on {spec.system_id}, "
                    f"sample step uses {system_id}"
                )

    hits: dict[str, list[str]] = {}
    for row in tables["deletion_requests.csv"]:
        matched = matching_non_deletion(row["request_text"])
        if matched:
            hits[row["case_id"]] = matched
    expected = [case.case_id for case in NON_DELETION_CASES]
    if list(hits) != expected or any(matched != [case_id] for case_id, matched in hits.items()):
        errors.append(
            "non-deletion phrases do not match "
            + ", ".join(expected)
            + f"; found {hits}"
        )
    for row in tables["sample_deletion_requests.csv"]:
        matched = matching_non_deletion(row["request_text"])
        if matched:
            errors.append(f"sample {row['case_id']} matches non-deletion {matched}")

    for row in tables["evidence_files.csv"]:
        origin = row["origin"]
        if origin not in EVIDENCE_ORIGINS_BY_NAME:
            errors.append(f"{row['file_id']} origin {origin} is not defined")
        suffix = Path(row["file_path"]).suffix.lstrip(".").lower()
        if suffix not in FILE_KINDS:
            errors.append(f"{row['file_id']} kind {suffix} is not defined")
        evidence_path = dataset / row["file_path"]
        if not evidence_path.is_file():
            errors.append(f"{row['file_id']} path {row['file_path']} is missing")
            continue
        origin_spec = EVIDENCE_ORIGINS_BY_NAME.get(origin)
        if origin_spec is not None and origin_spec.system_id:
            extra = declared_systems(evidence_path) - {origin_spec.system_id}
            if extra:
                errors.append(
                    f"{row['file_id']} origin {origin} is pinned to "
                    f"{origin_spec.system_id} but declares {', '.join(sorted(extra))}"
                )

    # DictReader preserves first-seen order. Surface each distinct problem once
    # while keeping that order, so a new name fails the run without a flood.
    unique: list[str] = []
    seen: set[str] = set()
    for error in errors:
        if error not in seen:
            seen.add(error)
            unique.append(error)
    return unique


def build_profile(dataset: Path, tables: dict[str, list[dict[str, str]]]) -> dict[str, object]:
    activity = tables["system_activity.csv"]
    evidence = tables["evidence_files.csv"]
    manifest = []
    for row in sorted(evidence, key=lambda item: int(item["file_id"].rsplit("_", 1)[1])):
        origin = EVIDENCE_ORIGINS_BY_NAME[row["origin"]]
        kind = Path(row["file_path"]).suffix.lstrip(".").lower()
        manifest.append(
            {
                "file_id": row["file_id"],
                "file_path": row["file_path"],
                "origin": row["origin"],
                "captured_at": row["captured_at"],
                "file_kind": kind,
                "origin_role": origin.role,
                "related_system_id": origin.system_id or "",
            }
        )

    sample_systems: Counter[str] = Counter()
    sample_prefixes: Counter[str] = Counter()
    sample_resources = 0
    for row in tables["sample_output.csv"]:
        for step in json.loads(row["steps_json"]):
            sample_systems[step["system_id"]] += 1
            sample_prefixes[resource_prefix(step["resource_id"])] += 1
            sample_resources += 1

    return {
        "row_counts": {table: len(tables[filename]) for filename, table, _ in TABLES},
        "event_types": _counter_rows(Counter(row["event_type"] for row in activity)),
        "source_systems": _counter_rows(Counter(row["source_system"] for row in activity)),
        "target_systems": _counter_rows(Counter(row["target_system"] for row in activity)),
        "resource_prefixes": _counter_rows(
            Counter(resource_prefix(row["resource_id"]) for row in activity)
        ),
        "reported_results": _counter_rows(
            Counter(row["reported_result"] for row in activity)
        ),
        "audit_fields": _counter_rows(
            Counter(row["field_name"] for row in tables["user_audit_log.csv"])
        ),
        "full_reported_statuses": _counter_rows(
            Counter(row["reported_status"] for row in tables["deletion_requests.csv"])
        ),
        "sample_reported_statuses": _counter_rows(
            Counter(row["reported_status"] for row in tables["sample_deletion_requests.csv"])
        ),
        "sample_deletion_statuses": _counter_rows(
            Counter(row["deletion_status"] for row in tables["sample_output.csv"])
        ),
        "evidence_kinds": _counter_rows(Counter(item["file_kind"] for item in manifest)),
        "evidence_origins": _counter_rows(Counter(item["origin"] for item in manifest)),
        "evidence_manifest": manifest,
        "sample_systems": _counter_rows(sample_systems),
        "sample_prefixes": _counter_rows(sample_prefixes),
        "sample_resource_steps": sample_resources,
        "non_deletion_cases": [
            (case.case_id, case.label, case.phrase) for case in NON_DELETION_CASES
        ],
    }


def _table(headers: tuple[str, ...], rows: list[tuple[object, ...]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        cells = [str(cell).replace("|", "/") for cell in row]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def render_profile(profile: dict[str, object]) -> str:
    row_counts = profile["row_counts"]
    assert isinstance(row_counts, dict)
    sections = [
        "# Warehouse profile",
        "",
        "Generated by `python3 -m src.ingest` from `dataset/`. Do not edit by hand.",
        "`tests/test_milestone1.py` fails if a fresh run would change this file.",
        "",
        "## Row counts",
        "",
        _table(
            ("table", "rows"),
            [(name, row_counts[name]) for _, name, _ in TABLES],
        ),
        "",
        "## Event types",
        "",
        _table(("event_type", "count"), profile["event_types"]),  # type: ignore[arg-type]
        "",
        "## Reported results",
        "",
        _table(("reported_result", "count"), profile["reported_results"]),  # type: ignore[arg-type]
        "",
        "## Source systems",
        "",
        _table(("source_system", "count"), profile["source_systems"]),  # type: ignore[arg-type]
        "",
        "## Target systems",
        "",
        _table(("target_system", "count"), profile["target_systems"]),  # type: ignore[arg-type]
        "",
        "## Resource prefixes",
        "",
        _table(
            ("prefix", "count", "system_id", "data_category", "required_action"),
            [
                (
                    prefix,
                    count,
                    spec.system_id or "",
                    spec.data_category or "",
                    spec.required_action or "",
                )
                for prefix, count in profile["resource_prefixes"]  # type: ignore[union-attr]
                for spec in (RESOURCE_PREFIXES_BY_NAME[prefix],)
            ],
        ),
        "",
        "## Identity audit fields",
        "",
        _table(("field_name", "count"), profile["audit_fields"]),  # type: ignore[arg-type]
        "",
        "## Request statuses",
        "",
        "Full `deletion_requests.csv`:",
        "",
        _table(("reported_status", "count"), profile["full_reported_statuses"]),  # type: ignore[arg-type]
        "",
        "Sample requests:",
        "",
        _table(("reported_status", "count"), profile["sample_reported_statuses"]),  # type: ignore[arg-type]
        "",
        "Sample answers:",
        "",
        _table(("deletion_status", "count"), profile["sample_deletion_statuses"]),  # type: ignore[arg-type]
        "",
        "## Evidence kinds",
        "",
        _table(("file_kind", "count"), profile["evidence_kinds"]),  # type: ignore[arg-type]
        "",
        "## Evidence origins",
        "",
        _table(
            ("origin", "count", "role", "system_id"),
            [
                (
                    origin,
                    count,
                    EVIDENCE_ORIGINS_BY_NAME[origin].role,
                    EVIDENCE_ORIGINS_BY_NAME[origin].system_id or "",
                )
                for origin, count in profile["evidence_origins"]  # type: ignore[union-attr]
            ],
        ),
        "",
        "## Evidence manifest",
        "",
        _table(
            (
                "file_id",
                "captured_at",
                "origin",
                "kind",
                "role",
                "system_id",
                "path",
            ),
            [
                (
                    item["file_id"],
                    item["captured_at"],
                    item["origin"],
                    item["file_kind"],
                    item["origin_role"],
                    item["related_system_id"],
                    item["file_path"],
                )
                for item in profile["evidence_manifest"]  # type: ignore[union-attr]
            ],
        ),
        "",
        "## Sample coverage",
        "",
        f"Sample steps: {profile['sample_resource_steps']}.",
        "Every sample `system_id` is a canonical system.",
        "Every sample `resource_id` uses a defined prefix whose owning system matches the step.",
        "",
        _table(("system_id", "sample_steps"), profile["sample_systems"]),  # type: ignore[arg-type]
        "",
        _table(("resource_prefix", "sample_steps"), profile["sample_prefixes"]),  # type: ignore[arg-type]
        "",
        "## Non-deletion cases",
        "",
        "These ten `deletion_requests.csv` rows do not authorize deletion.",
        "Each phrase occurs in that case and in no other request, including the sample.",
        "",
        _table(("case_id", "label", "phrase"), profile["non_deletion_cases"]),  # type: ignore[arg-type]
        "",
    ]
    return "\n".join(sections)


def create_schema(conn: sqlite3.Connection) -> None:
    statements = [
        """
        CREATE TABLE deletion_requests (
            case_id TEXT PRIMARY KEY,
            email TEXT NOT NULL,
            requested_at TEXT NOT NULL,
            reported_status TEXT NOT NULL,
            reported_at TEXT NOT NULL,
            audit_at TEXT NOT NULL,
            request_text TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE sample_deletion_requests (
            case_id TEXT PRIMARY KEY,
            email TEXT NOT NULL,
            requested_at TEXT NOT NULL,
            reported_status TEXT NOT NULL,
            reported_at TEXT NOT NULL,
            audit_at TEXT NOT NULL,
            request_text TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE sample_output (
            case_id TEXT PRIMARY KEY,
            deletion_status TEXT NOT NULL,
            steps_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE user_identities (
            user_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            phone TEXT NOT NULL,
            email_hash TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE user_audit_log (
            audit_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            event_time TEXT NOT NULL,
            field_name TEXT NOT NULL,
            old_value TEXT NOT NULL,
            new_value TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE system_activity (
            activity_id TEXT PRIMARY KEY,
            event_time TEXT NOT NULL,
            event_type TEXT NOT NULL,
            source_system TEXT NOT NULL,
            target_system TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            reported_result TEXT NOT NULL,
            details TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE deletion_rules (
            rule_id TEXT PRIMARY KEY,
            data_category TEXT NOT NULL,
            condition TEXT NOT NULL,
            required_action TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE evidence_files (
            file_id TEXT PRIMARY KEY,
            file_path TEXT NOT NULL,
            origin TEXT NOT NULL,
            captured_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE output_template (
            case_id TEXT PRIMARY KEY,
            deletion_status TEXT NOT NULL,
            steps_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE evidence_manifest (
            file_id TEXT PRIMARY KEY,
            file_path TEXT NOT NULL,
            origin TEXT NOT NULL,
            captured_at TEXT NOT NULL,
            file_kind TEXT NOT NULL,
            origin_role TEXT NOT NULL,
            related_system_id TEXT NOT NULL
        )
        """,
        "CREATE INDEX idx_identities_email ON user_identities(email)",
        "CREATE INDEX idx_audit_user ON user_audit_log(user_id)",
        "CREATE INDEX idx_audit_field ON user_audit_log(field_name)",
        "CREATE INDEX idx_activity_resource ON system_activity(resource_id)",
        "CREATE INDEX idx_activity_type ON system_activity(event_type)",
        "CREATE INDEX idx_activity_time ON system_activity(event_time)",
        "CREATE INDEX idx_activity_target ON system_activity(target_system)",
        "CREATE INDEX idx_evidence_captured ON evidence_files(captured_at)",
    ]
    for statement in statements:
        conn.execute(statement)


def load_warehouse(
    dataset: Path,
    db_path: Path,
    tables: dict[str, list[dict[str, str]]],
    profile: dict[str, object],
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    try:
        create_schema(conn)
        for filename, table, _ in TABLES:
            columns = CSV_COLUMNS[filename]
            placeholders = ", ".join("?" for _ in columns)
            column_sql = ", ".join(columns)
            conn.executemany(
                f"INSERT INTO {table} ({column_sql}) VALUES ({placeholders})",
                [tuple(row[column] for column in columns) for row in tables[filename]],
            )
        manifest = profile["evidence_manifest"]
        assert isinstance(manifest, list)
        conn.executemany(
            """
            INSERT INTO evidence_manifest (
                file_id, file_path, origin, captured_at, file_kind, origin_role,
                related_system_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    item["file_id"],
                    item["file_path"],
                    item["origin"],
                    item["captured_at"],
                    item["file_kind"],
                    item["origin_role"],
                    item["related_system_id"],
                )
                for item in manifest
            ],
        )
        conn.commit()
    finally:
        conn.close()


def prepare(dataset: Path) -> tuple[dict[str, object], str]:
    tables = read_dataset(dataset)
    errors = collect_errors(dataset, tables)
    if errors:
        raise WarehouseError(errors)
    profile = build_profile(dataset, tables)
    return profile, render_profile(profile)


def write_outputs(
    dataset: Path,
    db_path: Path,
    profile_path: Path,
) -> dict[str, object]:
    tables = read_dataset(dataset)
    errors = collect_errors(dataset, tables)
    if errors:
        raise WarehouseError(errors)
    profile = build_profile(dataset, tables)
    text = render_profile(profile)
    load_warehouse(dataset, db_path, tables, profile)
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    profile_path.write_text(text, encoding="utf-8", newline="\n")
    return profile


def summary(profile: dict[str, object], db_path: Path, profile_path: Path) -> str:
    systems = profile["sample_systems"]
    assert isinstance(systems, list)
    cases = profile["non_deletion_cases"]
    assert isinstance(cases, list)
    case_ids = ", ".join(case[0] for case in cases)
    return "\n".join(
        [
            f"Loaded 9 CSVs into {display_path(db_path)}",
            f"Wrote {display_path(profile_path)}",
            f"Event types: {len(profile['event_types'])}",
            f"Canonical systems: {len(CANONICAL_SYSTEM_IDS)}",
            f"Sample systems defined: {len(systems)}",
            f"Sample resource steps defined: {profile['sample_resource_steps']}",
            f"Non-deletion cases: {case_ids}",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the deletion-audit warehouse.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate the dataset and the committed profile without writing.",
    )
    args = parser.parse_args(argv)
    dataset = args.dataset.resolve()
    db_path = args.db.resolve()
    profile_path = args.profile.resolve()
    try:
        profile, text = prepare(dataset)
    except WarehouseError as exc:
        print(exc)
        return 1
    if args.check:
        committed = profile_path.read_text(encoding="utf-8") if profile_path.is_file() else ""
        if committed != text:
            print(f"{display_path(profile_path)} does not match a fresh profile")
            return 1
        print(f"Profile matches {display_path(profile_path)}")
        print(f"Sample systems defined: {len(profile['sample_systems'])}")
        return 0
    profile = write_outputs(dataset, db_path, profile_path)
    print(summary(profile, db_path, profile_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
