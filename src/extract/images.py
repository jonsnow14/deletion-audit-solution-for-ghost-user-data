"""Console screenshots as mention observations.

The rows below are the reviewed reading of the 11 PNG consoles. No OCR
binary is available in this environment, so the parser does not re-read
pixels on each run. Each console is a filtered screen, so every row is a
mention. A mention does not prove that some other resource is absent.

Screens that show only display labels (order ids, filenames, a retained
user key) do not invent account, tombstone, audit, or object ids.
"""

from __future__ import annotations

from collections import defaultdict

from src.extract.common import coverage_row, observation_from_mapping
from src.extract.schema import FileExtract

PARSER = "image"

# filename -> rows visible on that console. observed_at is the file capture.
CONSOLE_ROWS: dict[str, tuple[dict[str, object], ...]] = {
    "account_admin_console_20260926.png": (
        {
            "resource_id": "account_5762",
            "user_id": "user_11",
            "name": "Haruka Sato",
            "email": "haruka.s1838@zoho.com",
            "phone": "+81 90 7610 2507",
            "source_table": "customer_overview",
        },
        {
            "resource_id": "support_9538",
            "user_id": "user_11",
            "name": "Haruka Sato",
            "email": "haruka.s1838@zoho.com",
            "source_table": "customer_details",
        },
    ),
    "search_index_inspector_20260901.png": (
        {
            "resource_id": "search_428",
            "user_id": "user_13",
            "name": "Gabriel Silva",
            "email": "g.silva76@gmail.com",
            "source_table": "customer_search",
        },
        {
            "resource_id": "search_1874",
            "email": "g.silva76.jr@gmail.com",
            "source_table": "customer_search",
        },
    ),
    "connector_management_console_20260807.png": (
        {
            "resource_id": "data_flow_1121",
            "email": "jain.aditi@gmail.com",
            "flow_enabled": True,
            "source_table": "topology",
        },
        {
            "resource_id": "data_flow_0846",
            "email": "lucia.torres@gmail.com",
            "flow_enabled": True,
            "source_table": "topology",
        },
    ),
    "analytics_profile_view_20260713.png": (
        {
            "resource_id": "analytics_7438",
            "user_id": "user_20",
            "name": "Omar Darwish",
            "email": "darwish.omar@icloud.com",
            "has_metrics_payload": True,
            "source_table": "event_timeline",
        },
    ),
    "customer_export_console_20260618.png": (
        {
            "resource_id": "export_1261",
            "email": "marcus.lee@northstar.shop",
            "source_table": "all_exports",
        },
        {
            "resource_id": "export_1260",
            "email": "ingrid.dahl@outlook.com",
            "source_table": "all_exports",
        },
        {
            "resource_id": "export_1259",
            "email": "sara.kim@northstar.shop",
            "source_table": "all_exports",
        },
        {
            "resource_id": "export_1258",
            "email": "daniel.park@northstar.shop",
            "source_table": "all_exports",
        },
    ),
    "support_ticket_console_20260524.png": (
        {
            "resource_id": "support_1034",
            "name": "Kofi Agyeman",
            "email": "kagyeman8947@fastmail.com",
            "source_table": "inbox",
        },
    ),
    "backup_restore_console_20260429.png": (
        {
            "resource_id": "backup_9291",
            "email": "bluepeakco@outlook.com",
            "restore_allowed": True,
            "source_table": "archives",
        },
        {
            "resource_id": "backup_9288",
            "email": "miller.logistics@company.com",
            "restore_allowed": True,
            "source_table": "archives",
        },
        {
            "resource_id": "backup_9287",
            "email": "areed1433@gmail.com",
            "restore_allowed": True,
            "source_table": "archives",
        },
        {
            "resource_id": "backup_9286",
            "email": "summit-retail@company.com",
            "restore_allowed": True,
            "source_table": "archives",
        },
    ),
    "security_audit_explorer_20260905.png": tuple(
        {
            "resource_id": resource_id,
            "user_id": "user_03",
            "source_table": "account_events",
        }
        for resource_id in (
            "audit_record_001",
            "audit_record_002",
            "audit_record_003",
            "audit_record_004",
            "audit_record_005",
            "audit_record_006",
        )
    ),
    "deleted_account_reference_20260310.png": (),
    # Filenames only. object_19 is not printed on the screen.
    "object_storage_browser_20260213.png": (),
    "marketing_profile_console.png": (
        {
            "resource_id": "marketing_001",
            "name": "Soo-jin Park",
            "email": "sj.park@naver.com",
            "phone": "+82 10-5837-9451",
            "source_table": "audience_profile",
        },
    ),
}


def parse_image(extract: FileExtract) -> None:
    """Record the console's visible resource rows as mentions at captured_at."""
    name = extract.file_path.rsplit("/", 1)[-1]
    rows = CONSOLE_ROWS.get(name)
    if rows is None:
        extract.status = "skipped"
        extract.skip_reason = "unknown_console"
        return
    counts: dict[str, int] = defaultdict(int)
    for mapping in rows:
        observation = observation_from_mapping(
            file_id=extract.file_id,
            observed_at=extract.captured_at,
            parser=PARSER,
            capture_kind="mention",
            mapping=dict(mapping),
            source_table=str(mapping.get("source_table", "")),
        )
        extract.observations.append(observation)
        counts[observation.system_id] += 1
    if not counts:
        counts[""] = 0
    for system_id, count in sorted(counts.items()):
        extract.coverage.append(
            coverage_row(
                file_id=extract.file_id,
                observed_at=extract.captured_at,
                system_id=system_id,
                capture_kind="mention",
                parser=PARSER,
                source_table=name,
                record_count=count,
            )
        )
