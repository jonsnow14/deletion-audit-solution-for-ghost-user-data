"""Run structured evidence parsers once and write the observation cache.

From the repository root:

    python3 -m src.extract
    python3 -m src.extract --check
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from collections import Counter
from pathlib import Path

from src.dictionary import CANONICAL_SYSTEM_IDS, CSV_COLUMNS, OBSERVATION_RESULTS
from src.extract.common import dumps_stable, file_sha256
from src.extract.images import parse_image
from src.extract.json_files import parse_json_file
from src.extract.logs import parse_log_file
from src.extract.pdf import parse_pdf_file
from src.extract.schema import Coverage, FileExtract, Observation, Reject
from src.extract.sql import parse_sql_file
from src.extract.txt import parse_handover
from src.ingest import DEFAULT_DATASET, REPO_ROOT, display_path

DEFAULT_DB = REPO_ROOT / "data" / "observations.sqlite"
DEFAULT_JSONL = REPO_ROOT / "data" / "observations.jsonl"
DEFAULT_REPORT = REPO_ROOT / "data" / "extract_report.md"


class ExtractError(Exception):
    pass


def load_manifest(dataset: Path) -> list[dict[str, str]]:
    path = dataset / "evidence_files.csv"
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        header = tuple(reader.fieldnames or ())
        if header != CSV_COLUMNS["evidence_files.csv"]:
            raise ExtractError(f"evidence_files.csv columns {header}")
        return list(reader)


def extract_file(dataset: Path, row: dict[str, str]) -> FileExtract:
    relative = row["file_path"]
    path = dataset / relative
    kind = path.suffix.lstrip(".").lower()
    extract = FileExtract(
        file_id=row["file_id"],
        file_path=relative,
        origin=row["origin"],
        captured_at=row["captured_at"],
        file_kind=kind,
        sha256=file_sha256(path) if path.is_file() else "",
        parser="",
        status="ok",
    )
    if not path.is_file():
        extract.status = "missing"
        extract.skip_reason = "file_missing"
        extract.rejects.append(
            Reject(extract.file_id, "run", 0, "file_missing", relative)
        )
        return extract
    try:
        if kind == "png":
            extract.parser = "image"
            parse_image(extract)
        elif kind == "txt":
            extract.parser = "handover_text"
            parse_handover(extract, path.read_text(encoding="utf-8"))
        elif kind == "json":
            extract.parser = "json"
            parse_json_file(extract, json.loads(path.read_text(encoding="utf-8")))
        elif kind == "sql":
            extract.parser = "sql"
            parse_sql_file(extract, path.read_text(encoding="utf-8"))
        elif kind == "log":
            extract.parser = "log"
            parse_log_file(extract, path.read_text(encoding="utf-8", errors="replace"), row["origin"])
        elif kind == "pdf":
            extract.parser = "pdf"
            parse_pdf_file(extract, path)
        else:
            extract.status = "skipped"
            extract.skip_reason = f"unknown_kind_{kind}"
    except (OSError, json.JSONDecodeError, UnicodeError) as exc:
        extract.status = "error"
        extract.rejects.append(
            Reject(extract.file_id, extract.parser or "run", 0, "parser_exception", str(exc)[:240])
        )
    return extract


def sort_observations(rows: list[Observation]) -> list[Observation]:
    return sorted(
        rows,
        key=lambda item: (
            item.file_id,
            item.observed_at,
            item.system_id,
            item.resource_id,
            item.parser,
            item.result,
            item.subject_reference,
        ),
    )


def sort_coverage(rows: list[Coverage]) -> list[Coverage]:
    return sorted(
        rows,
        key=lambda item: (
            item.file_id,
            item.system_id,
            item.replica_role,
            item.source_table,
        ),
    )


def sort_rejects(rows: list[Reject]) -> list[Reject]:
    return sorted(rows, key=lambda item: (item.file_id, item.line_no, item.reason))


def collect(dataset: Path) -> tuple[list[FileExtract], list[Observation], list[Coverage], list[Reject]]:
    files = [extract_file(dataset, row) for row in load_manifest(dataset)]
    observations: list[Observation] = []
    coverage: list[Coverage] = []
    rejects: list[Reject] = []
    for item in files:
        observations.extend(item.observations)
        coverage.extend(item.coverage)
        rejects.extend(item.rejects)
    return files, sort_observations(observations), sort_coverage(coverage), sort_rejects(rejects)


def render_report(
    files: list[FileExtract],
    observations: list[Observation],
    coverage: list[Coverage],
    rejects: list[Reject],
) -> str:
    by_parser = Counter(item.parser for item in observations)
    by_system = Counter(item.system_id or "(none)" for item in observations)
    by_result = Counter(item.result for item in observations)
    by_kind = Counter(item.capture_kind for item in observations)
    by_file_kind = Counter(item.file_kind for item in files)
    skip = [item for item in files if item.status == "skipped"]
    reject_reasons = Counter(item.reason for item in rejects)
    parsed = sum(1 for item in files if item.status == "ok")
    lines = [
        "# Extract report",
        "",
        "Generated by `python3 -m src.extract` from `dataset/evidence/`. Do not edit by hand.",
        "`tests/test_milestone2.py` fails if a fresh run would change this file.",
        "",
        "## Files",
        "",
        f"Manifest files: {len(files)}.",
        f"Parsed: {parsed}.",
        f"Skipped: {len(skip)}.",
        f"Observations: {len(observations)}.",
        f"Coverage rows: {len(coverage)}.",
        f"Rejected lines: {len(rejects)}.",
        "",
        _md_table(("file_kind", "count"), sorted(by_file_kind.items())),
        "",
        "## Skipped files",
        "",
        "PNG consoles are parsed as mentions. A skipped file is missing or an unknown kind.",
        "",
        _md_table(
            ("file_id", "kind", "reason", "path"),
            [
                (item.file_id, item.file_kind, item.skip_reason, item.file_path)
                for item in skip
            ],
        ),
        "",
        "## Observations by parser",
        "",
        _md_table(("parser", "count"), sorted(by_parser.items())),
        "",
        "## Observations by system",
        "",
        _md_table(("system_id", "count"), sorted(by_system.items(), key=lambda kv: (-kv[1], kv[0]))),
        "",
        "## Observations by result",
        "",
        _md_table(("result", "count"), sorted(by_result.items(), key=lambda kv: (-kv[1], kv[0]))),
        "",
        "## Capture kinds",
        "",
        _md_table(("capture_kind", "count"), sorted(by_kind.items())),
        "",
        "## Rejected lines",
        "",
        "Rejected lines are the model backlog. Infra noise is skipped, not rejected.",
        "",
    ]
    if reject_reasons:
        lines.append(
            _md_table(
                ("reason", "count"),
                sorted(reject_reasons.items(), key=lambda kv: (-kv[1], kv[0])),
            )
        )
        lines.append("")
    else:
        lines.extend(["No rejected lines.", ""])
    if rejects:
        lines.append("### Reject excerpts")
        lines.append("")
        lines.append(_md_table(
            ("file_id", "line", "reason", "excerpt"),
            [
                (item.file_id, item.line_no, item.reason, item.excerpt.replace("|", "/"))
                for item in rejects[:80]
            ],
        ))
        lines.append("")
    lines.extend(
        [
            "## Fixture checks recorded in the report",
            "",
            _fixture_lines(observations, coverage, files),
            "",
        ]
    )
    return "\n".join(lines)


def _fixture_lines(
    observations: list[Observation],
    coverage: list[Coverage],
    files: list[FileExtract],
) -> str:
    def find(file_id: str, resource_id: str) -> list[Observation]:
        return [row for row in observations if row.file_id == file_id and row.resource_id == resource_id]

    parsed_png = sum(1 for item in files if item.file_kind == "png" and item.status == "ok")
    rows = [
        (
            "evidence_03 account_4248",
            ", ".join(sorted({row.result for row in find("evidence_03", "account_4248")})) or "MISSING",
        ),
        (
            "evidence_03 analytics_2034",
            ", ".join(sorted({row.result for row in find("evidence_03", "analytics_2034")})) or "MISSING",
        ),
        (
            "evidence_54 account_005",
            ", ".join(
                sorted(
                    f"{row.replica_role}:{row.result}"
                    for row in find("evidence_54", "account_005")
                )
            )
            or "MISSING",
        ),
        (
            "evidence_56 analytics_901",
            ", ".join(sorted({row.result for row in find("evidence_56", "analytics_901")})) or "MISSING",
        ),
        (
            "evidence_51 tombstone_440",
            ", ".join(sorted({row.result for row in find("evidence_51", "tombstone_440")})) or "MISSING",
        ),
        (
            "evidence_51 tombstone_9178",
            ", ".join(sorted({row.result for row in find("evidence_51", "tombstone_9178")})) or "MISSING",
        ),
        (
            "analytics_9914",
            ", ".join(
                sorted(
                    {
                        f"{row.file_id}:{row.result}"
                        for row in observations
                        if row.resource_id == "analytics_9914"
                    }
                )
            )
            or "MISSING",
        ),
        ("png files parsed", str(parsed_png)),
        (
            "evidence_04 account_5762",
            ", ".join(sorted({row.result for row in find("evidence_04", "account_5762")}))
            or "MISSING",
        ),
        (
            "evidence_37 audit records",
            ", ".join(
                sorted(
                    {
                        row.resource_id
                        for row in observations
                        if row.file_id == "evidence_37" and row.resource_id
                    }
                )
            )
            or "MISSING",
        ),
        (
            "legal PDF resource ids",
            ", ".join(
                sorted(
                    {
                        row.resource_id or "(none)"
                        for row in observations
                        if row.file_id == "evidence_27"
                    }
                )
            )
            or "MISSING",
        ),
        (
            "evidence_55 audit_record_003",
            ", ".join(sorted({row.result for row in find("evidence_55", "audit_record_003")}))
            or "MISSING",
        ),
    ]
    return _md_table(("fixture", "value"), rows)


def _md_table(headers: tuple[str, ...], rows: list[tuple[object, ...]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        cells = [str(cell).replace("|", "/") for cell in row]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def write_sqlite(
    db_path: Path,
    files: list[FileExtract],
    observations: list[Observation],
    coverage: list[Coverage],
    rejects: list[Reject],
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE file_extracts (
                file_id TEXT PRIMARY KEY,
                file_path TEXT NOT NULL,
                origin TEXT NOT NULL,
                captured_at TEXT NOT NULL,
                file_kind TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                parser TEXT NOT NULL,
                status TEXT NOT NULL,
                skip_reason TEXT NOT NULL,
                observation_count INTEGER NOT NULL,
                reject_count INTEGER NOT NULL
            );
            CREATE TABLE observations (
                file_id TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                system_id TEXT NOT NULL,
                resource_id TEXT NOT NULL,
                record_type TEXT NOT NULL,
                result TEXT NOT NULL,
                subject_reference TEXT NOT NULL,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                phone TEXT NOT NULL,
                email_hash TEXT NOT NULL,
                has_name INTEGER NOT NULL,
                has_email INTEGER NOT NULL,
                has_phone INTEGER NOT NULL,
                has_email_hash INTEGER NOT NULL,
                has_user_id INTEGER NOT NULL,
                has_metrics INTEGER NOT NULL,
                flow_enabled INTEGER,
                restore_allowed INTEGER,
                capture_kind TEXT NOT NULL,
                replica_role TEXT NOT NULL,
                source_table TEXT NOT NULL,
                parser TEXT NOT NULL
            );
            CREATE TABLE coverage (
                file_id TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                system_id TEXT NOT NULL,
                capture_kind TEXT NOT NULL,
                replica_role TEXT NOT NULL,
                source_table TEXT NOT NULL,
                parser TEXT NOT NULL,
                record_count INTEGER NOT NULL
            );
            CREATE TABLE rejects (
                file_id TEXT NOT NULL,
                parser TEXT NOT NULL,
                line_no INTEGER NOT NULL,
                reason TEXT NOT NULL,
                excerpt TEXT NOT NULL
            );
            CREATE INDEX idx_obs_resource ON observations(resource_id);
            CREATE INDEX idx_obs_file ON observations(file_id);
            CREATE INDEX idx_obs_system ON observations(system_id);
            """
        )
        conn.executemany(
            """
            INSERT INTO file_extracts (
                file_id, file_path, origin, captured_at, file_kind, sha256,
                parser, status, skip_reason, observation_count, reject_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    item.file_id,
                    item.file_path,
                    item.origin,
                    item.captured_at,
                    item.file_kind,
                    item.sha256,
                    item.parser,
                    item.status,
                    item.skip_reason,
                    len(item.observations),
                    len(item.rejects),
                )
                for item in files
            ],
        )
        conn.executemany(
            """
            INSERT INTO observations (
                file_id, observed_at, system_id, resource_id, record_type, result,
                subject_reference, user_id, name, email, phone, email_hash,
                has_name, has_email, has_phone, has_email_hash, has_user_id,
                has_metrics, flow_enabled, restore_allowed, capture_kind,
                replica_role, source_table, parser
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row.file_id,
                    row.observed_at,
                    row.system_id,
                    row.resource_id,
                    row.record_type,
                    row.result,
                    row.subject_reference,
                    row.user_id,
                    row.name,
                    row.email,
                    row.phone,
                    row.email_hash,
                    int(row.has_name),
                    int(row.has_email),
                    int(row.has_phone),
                    int(row.has_email_hash),
                    int(row.has_user_id),
                    int(row.has_metrics),
                    None if row.flow_enabled is None else int(row.flow_enabled),
                    None if row.restore_allowed is None else int(row.restore_allowed),
                    row.capture_kind,
                    row.replica_role,
                    row.source_table,
                    row.parser,
                )
                for row in observations
            ],
        )
        conn.executemany(
            """
            INSERT INTO coverage (
                file_id, observed_at, system_id, capture_kind, replica_role,
                source_table, parser, record_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row.file_id,
                    row.observed_at,
                    row.system_id,
                    row.capture_kind,
                    row.replica_role,
                    row.source_table,
                    row.parser,
                    row.record_count,
                )
                for row in coverage
            ],
        )
        conn.executemany(
            """
            INSERT INTO rejects (file_id, parser, line_no, reason, excerpt)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (row.file_id, row.parser, row.line_no, row.reason, row.excerpt)
                for row in rejects
            ],
        )
        conn.commit()
    finally:
        conn.close()


def write_jsonl(path: Path, observations: list[Observation]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in observations:
            handle.write(dumps_stable(row.as_dict()))
            handle.write("\n")


def validate(
    observations: list[Observation],
    files: list[FileExtract],
) -> list[str]:
    errors: list[str] = []
    for row in observations:
        if row.result not in OBSERVATION_RESULTS:
            errors.append(f"{row.file_id} {row.resource_id} result {row.result}")
        if row.system_id and row.system_id not in CANONICAL_SYSTEM_IDS:
            errors.append(f"{row.file_id} {row.resource_id} system {row.system_id}")
        if row.capture_kind not in {"inventory", "mention"}:
            errors.append(f"{row.file_id} capture_kind {row.capture_kind}")
    if len(files) != 94:
        errors.append(f"expected 94 evidence files, got {len(files)}")
    png = [item for item in files if item.file_kind == "png"]
    if len(png) != 11:
        errors.append(f"expected 11 png files, got {len(png)}")
    if any(item.status != "ok" or item.parser != "image" for item in png):
        errors.append("png consoles must parse as image mentions")
    image_rows = [row for row in observations if row.parser == "image"]
    if any(row.capture_kind != "mention" for row in image_rows):
        errors.append("image observations must be mentions")
    return errors


def run_extract(
    dataset: Path,
    db_path: Path,
    jsonl_path: Path,
    report_path: Path,
) -> tuple[str, list[FileExtract], list[Observation], list[Coverage], list[Reject]]:
    files, observations, coverage, rejects = collect(dataset)
    errors = validate(observations, files)
    if errors:
        raise ExtractError("\n".join(errors))
    report = render_report(files, observations, coverage, rejects)
    write_sqlite(db_path, files, observations, coverage, rejects)
    write_jsonl(jsonl_path, observations)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8", newline="\n")
    return report, files, observations, coverage, rejects


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Parse structured evidence into observations.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_JSONL)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Parse and compare the committed extract report without writing the cache.",
    )
    args = parser.parse_args(argv)
    dataset = args.dataset.resolve()
    db_path = args.db.resolve()
    jsonl_path = args.jsonl.resolve()
    report_path = args.report.resolve()
    try:
        files, observations, coverage, rejects = collect(dataset)
        errors = validate(observations, files)
        if errors:
            raise ExtractError("\n".join(errors))
        report = render_report(files, observations, coverage, rejects)
    except ExtractError as exc:
        print(exc)
        return 1
    if args.check:
        committed = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
        if committed != report:
            print(f"{display_path(report_path)} does not match a fresh extract report")
            return 1
        print(f"Extract report matches {display_path(report_path)}")
        print(f"Observations: {len(observations)}")
        print(f"Rejected lines: {len(rejects)}")
        return 0
    write_sqlite(db_path, files, observations, coverage, rejects)
    write_jsonl(jsonl_path, observations)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8", newline="\n")
    print(
        "\n".join(
            [
                f"Wrote {display_path(db_path)}",
                f"Wrote {display_path(jsonl_path)}",
                f"Wrote {display_path(report_path)}",
                f"Files: {len(files)}",
                f"Observations: {len(observations)}",
                f"Coverage rows: {len(coverage)}",
                f"Rejected lines: {len(rejects)}",
            ]
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
