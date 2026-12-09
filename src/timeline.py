"""State of each linked resource at audit_at.

Latest direct sighting at or before audit_at wins. A surviving replica copy
beats an empty primary at the same time. An account missing from the latest
account inventory is absent.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from src.dictionary import RESOURCE_PREFIXES_BY_NAME, owning_system, resource_prefix
from src.extract.schema import Coverage, Observation
from src.link import CaseLinks, parse_ts, prefix_of, system_for

PRESENT_RESULTS = frozenset({"FOUND", "IDENTIFIABLE", "ACTIVE"})
ABSENT_RESULTS = frozenset({"NOT_FOUND", "OMITTED"})

# A worker claim is used only when no file names the resource. The latest
# successful claim at or before audit_at supplies the state, and its
# activity_id is the citation.
CLAIM_STATE: dict[str, tuple[str, bool | None, bool | None]] = {
    "DELETE_RECORD": ("NOT_FOUND", None, None),
    "ANONYMIZE_RECORD": ("ANONYMIZED", None, None),
    "REDACT_RECORD": ("REDACTED", None, None),
    "DISABLE_DATA_FLOW": ("DISABLED", False, None),
    "BLOCK_RESTORE": ("BLOCKED", None, False),
    "RETAIN_RECORD": ("FOUND", None, None),
}


@dataclass(frozen=True)
class ResourceView:
    resource_id: str
    system_id: str
    record_type: str
    result: str
    has_name: bool
    has_email: bool
    has_phone: bool
    has_email_hash: bool
    has_user_id: bool
    has_metrics: bool
    flow_enabled: bool | None
    restore_allowed: bool | None
    evidence_id: str
    observed_at: str


def _in_scope(observed_at: str, audit_at: str) -> bool:
    if not observed_at:
        return False
    return parse_ts(observed_at) <= parse_ts(audit_at)


def _file_in_scope(
    file_id: str,
    audit_at: str,
    captured_at: dict[str, str] | None,
) -> bool:
    """A file captured after audit_at is not available, even if a row inside is older."""
    if not captured_at:
        return True
    stamp = captured_at.get(file_id, "")
    if not stamp:
        return False
    return parse_ts(stamp) <= parse_ts(audit_at)


def _flags(rows: list[Observation]) -> dict[str, bool]:
    return {
        "has_name": any(row.has_name for row in rows),
        "has_email": any(row.has_email for row in rows),
        "has_phone": any(row.has_phone for row in rows),
        "has_email_hash": any(row.has_email_hash for row in rows),
        "has_user_id": any(row.has_user_id for row in rows),
        "has_metrics": any(row.has_metrics for row in rows),
    }


def _flow_enabled(rows: list[Observation]) -> bool | None:
    if any(row.result == "ACTIVE" or row.flow_enabled is True for row in rows):
        return True
    if any(row.result == "DISABLED" or row.flow_enabled is False for row in rows):
        return False
    return None


def _restore_allowed(rows: list[Observation]) -> bool | None:
    if any(row.result == "ACTIVE" or row.restore_allowed is True for row in rows):
        return True
    if any(row.result == "BLOCKED" or row.restore_allowed is False for row in rows):
        return False
    return None


def _pick_result(rows: list[Observation]) -> Observation:
    present = [row for row in rows if row.result in PRESENT_RESULTS]
    pool = present or rows
    return min(pool, key=lambda row: (row.file_id, row.replica_role, row.result))


def _view_from_observations(
    resource_id: str,
    system_id: str,
    rows: list[Observation],
) -> ResourceView:
    latest_at = max(row.observed_at for row in rows)
    latest = [row for row in rows if row.observed_at == latest_at]
    chosen = _pick_result(latest)
    live = [row for row in latest if row.result not in ABSENT_RESULTS] or latest
    flags = _flags(live)
    return ResourceView(
        resource_id=resource_id,
        system_id=system_id or system_for(resource_id, chosen.system_id),
        record_type=chosen.record_type,
        result=chosen.result,
        flow_enabled=_flow_enabled(latest),
        restore_allowed=_restore_allowed(latest),
        evidence_id=chosen.file_id,
        observed_at=chosen.observed_at,
        **flags,
    )


def _omitted_account(
    resource_id: str,
    system_id: str,
    coverage: list[Coverage],
    audit_at: str,
    captured_at: dict[str, str] | None,
) -> ResourceView | None:
    in_scope = [
        row
        for row in coverage
        if _file_in_scope(row.file_id, audit_at, captured_at)
        and _in_scope(row.observed_at, audit_at)
    ]
    # An empty schema-only snapshot is not an inventory. An empty account
    # collection inside a file that holds other records is.
    live_files = {row.file_id for row in in_scope if row.record_count > 0}
    inventories = [
        row
        for row in in_scope
        if row.system_id == "account_service"
        and row.capture_kind == "inventory"
        and row.parser != "log"
        and (row.record_count > 0 or row.file_id in live_files)
    ]
    if not inventories:
        return None
    chosen = max(
        inventories,
        key=lambda row: (
            row.observed_at,
            (captured_at or {}).get(row.file_id, ""),
            row.file_id,
        ),
    )
    return ResourceView(
        resource_id=resource_id,
        system_id=system_id or "account_service",
        record_type="USER_PROFILE",
        result="OMITTED",
        has_name=False,
        has_email=False,
        has_phone=False,
        has_email_hash=False,
        has_user_id=False,
        has_metrics=False,
        flow_enabled=None,
        restore_allowed=None,
        evidence_id=chosen.file_id,
        observed_at=chosen.observed_at,
    )


def _activity_view(
    resource_id: str,
    system_id: str,
    link: CaseLinks,
    activities: list[dict[str, str]] | None,
) -> ResourceView | None:
    """State from the latest successful worker claim when no file names the resource."""
    if not activities:
        return None
    audit_at = parse_ts(link.audit_at)
    claims = [
        row
        for row in activities
        if row.get("resource_id") == resource_id
        and row.get("event_time")
        and parse_ts(row["event_time"]) <= audit_at
        and row.get("event_type") in CLAIM_STATE
    ]
    if not claims:
        return None
    chosen = max(claims, key=lambda row: (row["event_time"], row.get("activity_id", "")))
    if chosen.get("reported_result") != "SUCCESS":
        return None
    result, flow_enabled, restore_allowed = CLAIM_STATE[chosen["event_type"]]
    record_type = ""
    try:
        spec = RESOURCE_PREFIXES_BY_NAME.get(resource_prefix(resource_id))
    except ValueError:
        spec = None
    if spec is not None and spec.data_category:
        record_type = spec.data_category
    return ResourceView(
        resource_id=resource_id,
        system_id=system_id,
        record_type=record_type,
        result=result,
        has_name=False,
        has_email=False,
        has_phone=False,
        has_email_hash=False,
        has_user_id=False,
        has_metrics=False,
        flow_enabled=flow_enabled,
        restore_allowed=restore_allowed,
        evidence_id=chosen.get("activity_id", ""),
        observed_at=chosen["event_time"],
    )


def views_for_case(
    link: CaseLinks,
    observations: list[Observation],
    coverage: list[Coverage],
    captured_at: dict[str, str] | None = None,
    activities: list[dict[str, str]] | None = None,
) -> list[ResourceView]:
    """Return one view per linked resource whose state is known at audit_at."""
    by_resource: dict[str, list[Observation]] = {}
    for row in observations:
        if not row.resource_id or row.resource_id not in link.resources:
            continue
        if not _in_scope(row.observed_at, link.audit_at):
            continue
        by_resource.setdefault(row.resource_id, []).append(row)
    grouped: dict[str, list[Observation]] = {}
    for resource_id, rows in by_resource.items():
        in_file = [
            row
            for row in rows
            if _file_in_scope(row.file_id, link.audit_at, captured_at)
        ]
        # A file exported after audit_at must not override a capture that
        # already existed. Use it only when nothing earlier names the resource.
        grouped[resource_id] = in_file or rows

    views: list[ResourceView] = []
    for resource_id in sorted(link.resource_ids):
        try:
            prefix = resource_prefix(resource_id)
        except ValueError:
            continue
        system_id = link.resources[resource_id].system_id or system_for(resource_id)
        if not system_id:
            try:
                system_id = owning_system(resource_id) or ""
            except KeyError:
                system_id = ""
        if not system_id:
            continue
        rows = grouped.get(resource_id, [])
        # `grouped` falls back to a later export when no earlier file names
        # the resource. That file is not available at audit_at, so it cannot
        # be cited. An in-scope account inventory still proves absence.
        late_only = bool(rows) and not any(
            _file_in_scope(row.file_id, link.audit_at, captured_at) for row in rows
        )
        if rows and not late_only:
            views.append(_view_from_observations(resource_id, system_id, rows))
            continue
        if prefix == "account" or prefix_of(resource_id) == "account":
            omitted = _omitted_account(
                resource_id,
                system_id,
                coverage,
                link.audit_at,
                captured_at,
            )
            if omitted is not None:
                late_view = _view_from_observations(resource_id, system_id, rows) if rows else None
                inventory_wins = late_view is None or (
                    late_view.result in ABSENT_RESULTS
                    or omitted.observed_at >= late_view.observed_at
                )
                if inventory_wins:
                    views.append(omitted)
                    continue
        if late_only:
            views.append(
                replace(
                    _view_from_observations(resource_id, system_id, rows),
                    evidence_id="",
                )
            )
            continue
        claimed = _activity_view(resource_id, system_id, link, activities)
        if claimed is not None:
            views.append(claimed)
    return views
