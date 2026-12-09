"""Parser for SQLite-compatible SQL evidence snapshots."""

from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path

from src.dictionary import CANONICAL_SYSTEM_IDS
from src.extract.common import blank, coverage_row, observation_from_mapping
from src.extract.schema import FileExtract, Reject

PARSER = "sql"

INVENTORY_TABLES = {
    "customer_profiles": ("account_service", "USER_PROFILE", ""),
    "customer_search_documents": ("search_service", "SEARCH_INDEX_ENTRY", ""),
    "customer_analytics_profiles": ("analytics_platform", "ANALYTICS_PROFILE", ""),
    "support_records": ("support_platform", "SUPPORT_MESSAGE", ""),
    "customer_exports": ("export_service", "USER_EXPORT", ""),
    "connector_subscriptions": ("integration_service", "DATA_FLOW", ""),
    "backup_restore_entries": ("backup_service", "BACKUP_ARCHIVE", ""),
    "security_audit_records": ("security_service", "SECURITY_AUDIT_LOG", ""),
    "customer_profiles_primary": ("account_service", "USER_PROFILE", "primary"),
    "customer_profiles_failover_replica": ("account_service", "USER_PROFILE", "failover"),
    "search_documents_primary": ("search_service", "SEARCH_INDEX_ENTRY", "primary"),
}

JSON_ROW_TABLES = {
    "customer_data_primary": "primary",
    "customer_data_read_replica": "replica",
    "customer_data_replica_ap_south": "replica",
    "customer_data_replica_eu_west": "replica",
    "customer_data_reporting_replica": "replica",
    "customer_data_failover_replica": "failover",
}

SKIP_TABLES = {"snapshot_scope"}


def replica_role_for(table: str) -> str:
    if table in JSON_ROW_TABLES:
        return JSON_ROW_TABLES[table]
    spec = INVENTORY_TABLES.get(table)
    if spec:
        return spec[2]
    if "failover" in table:
        return "failover"
    if "primary" in table:
        return "primary"
    if "replica" in table:
        return "replica"
    return ""


def parse_sql_file(extract: FileExtract, sql_text: str) -> None:
    tmp = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
    tmp.close()
    path = Path(tmp.name)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(sql_text)
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        ]
        for table in tables:
            if table in SKIP_TABLES:
                continue
            rows = list(conn.execute(f'SELECT * FROM "{table}"'))
            if table in JSON_ROW_TABLES:
                _parse_json_rows(extract, table, rows)
            elif table in INVENTORY_TABLES:
                _parse_inventory_rows(extract, table, rows)
            else:
                extract.rejects.append(
                    Reject(
                        extract.file_id,
                        PARSER,
                        0,
                        "unknown_sql_table",
                        table,
                    )
                )
    except sqlite3.Error as exc:
        extract.rejects.append(
            Reject(extract.file_id, PARSER, 0, "sql_exec_error", str(exc)[:240])
        )
    finally:
        conn.close()
        path.unlink(missing_ok=True)


def _parse_inventory_rows(extract: FileExtract, table: str, rows: list[sqlite3.Row]) -> None:
    system_id, record_type, replica_role = INVENTORY_TABLES[table]
    for row in rows:
        mapping = {key: row[key] for key in row.keys()}
        mapping["system"] = system_id
        mapping["record_type"] = record_type
        observed_at = blank(mapping.get("updated_at")) or blank(
            mapping.get("indexed_at")
        ) or extract.captured_at
        extract.observations.append(
            observation_from_mapping(
                file_id=extract.file_id,
                observed_at=observed_at,
                parser=PARSER,
                capture_kind="inventory",
                mapping=mapping,
                system_id=system_id,
                record_type=record_type,
                replica_role=replica_role,
                source_table=table,
                present_record=True,
            )
        )
    extract.coverage.append(
        coverage_row(
            file_id=extract.file_id,
            observed_at=extract.captured_at,
            system_id=system_id,
            capture_kind="inventory",
            parser=PARSER,
            replica_role=replica_role,
            source_table=table,
            record_count=len(rows),
        )
    )


def _parse_json_rows(extract: FileExtract, table: str, rows: list[sqlite3.Row]) -> None:
    replica_role = JSON_ROW_TABLES[table]
    counts: dict[str, int] = {}
    for row in rows:
        mapping = {key: row[key] for key in row.keys()}
        payload = mapping.get("record_json")
        parsed: dict[str, object]
        if isinstance(payload, str):
            try:
                loaded = json.loads(payload)
            except json.JSONDecodeError as exc:
                extract.rejects.append(
                    Reject(
                        extract.file_id,
                        PARSER,
                        0,
                        "invalid_record_json",
                        f"{table}:{exc}",
                    )
                )
                continue
            parsed = loaded if isinstance(loaded, dict) else {"value": loaded}
        elif isinstance(payload, dict):
            parsed = payload
        else:
            parsed = {}
        system_id = blank(mapping.get("origin_system"))
        if system_id not in CANONICAL_SYSTEM_IDS:
            system_id = ""
        merged = dict(parsed)
        merged.setdefault("system", system_id)
        merged.setdefault("resource_id", mapping.get("resource_id"))
        observed_at = blank(mapping.get("updated_at")) or extract.captured_at
        extract.observations.append(
            observation_from_mapping(
                file_id=extract.file_id,
                observed_at=observed_at,
                parser=PARSER,
                capture_kind="inventory",
                mapping=merged,
                system_id=system_id,
                replica_role=replica_role,
                source_table=table,
                present_record=True,
            )
        )
        if system_id:
            counts[system_id] = counts.get(system_id, 0) + 1
    for system_id, count in sorted(counts.items()):
        extract.coverage.append(
            coverage_row(
                file_id=extract.file_id,
                observed_at=extract.captured_at,
                system_id=system_id,
                capture_kind="inventory",
                parser=PARSER,
                replica_role=replica_role,
                source_table=table,
                record_count=count,
            )
        )
