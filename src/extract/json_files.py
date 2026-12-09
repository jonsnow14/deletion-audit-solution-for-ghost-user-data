"""Parsers for JSON service exports, snapshot bundles, and lookup records."""

from __future__ import annotations

from typing import Any

from src.dictionary import CANONICAL_SYSTEM_IDS
from src.extract.common import blank, coverage_row, observation_from_mapping
from src.extract.schema import FileExtract, Reject

PARSER = "json"


def parse_json_file(extract: FileExtract, data: Any) -> None:
    if not isinstance(data, dict):
        extract.rejects.append(
            Reject(
                file_id=extract.file_id,
                parser=PARSER,
                line_no=0,
                reason="json_root_not_object",
                excerpt=type(data).__name__,
            )
        )
        return
    if "service_exports" in data:
        _parse_service_exports(extract, data)
        return
    if "snapshots" in data:
        _parse_snapshot_bundle(extract, data)
        return
    if isinstance(data.get("records"), list) and data["records"]:
        sample = data["records"][0]
        if isinstance(sample, dict) and {"system", "resource_id", "result"} <= sample.keys():
            _parse_lookup_records(extract, data)
            return
        _parse_collection_records(extract, data)
        return
    if isinstance(data.get("records"), list):
        _parse_collection_records(extract, data)
        return
    extract.rejects.append(
        Reject(
            file_id=extract.file_id,
            parser=PARSER,
            line_no=0,
            reason="unrecognized_json_shape",
            excerpt=",".join(sorted(data.keys())[:12]),
        )
    )


def _parse_lookup_records(extract: FileExtract, data: dict[str, Any]) -> None:
    systems: dict[str, int] = {}
    fallback_time = blank(data.get("exported_at")) or extract.captured_at
    for index, record in enumerate(data.get("records") or [], start=1):
        if not isinstance(record, dict):
            extract.rejects.append(
                Reject(
                    extract.file_id,
                    PARSER,
                    index,
                    "lookup_record_not_object",
                    str(record)[:240],
                )
            )
            continue
        observed_at = blank(record.get("recorded_at")) or fallback_time
        obs = observation_from_mapping(
            file_id=extract.file_id,
            observed_at=observed_at,
            parser=PARSER,
            capture_kind="inventory",
            mapping=record,
            source_table="lookup_records",
        )
        extract.observations.append(obs)
        if obs.system_id:
            systems[obs.system_id] = systems.get(obs.system_id, 0) + 1
    for system_id, count in sorted(systems.items()):
        extract.coverage.append(
            coverage_row(
                file_id=extract.file_id,
                observed_at=fallback_time,
                system_id=system_id,
                capture_kind="inventory",
                parser=PARSER,
                source_table="lookup_records",
                record_count=count,
            )
        )


def _parse_collection_records(extract: FileExtract, data: dict[str, Any]) -> None:
    records = data.get("records") or []
    observed_at = (
        blank(data.get("captured_at"))
        or blank(data.get("exported_at"))
        or extract.captured_at
    )
    source = blank(data.get("source"))
    collection = blank(data.get("collection"))
    system_id = ""
    if "analytics" in source or collection.startswith("customer_analytics"):
        system_id = "analytics_platform"
    elif "export" in source or "export" in collection:
        system_id = "export_service"
    for record in records:
        if not isinstance(record, dict):
            continue
        mapping = dict(record)
        if system_id:
            mapping.setdefault("system", system_id)
        extract.observations.append(
            observation_from_mapping(
                file_id=extract.file_id,
                observed_at=observed_at,
                parser=PARSER,
                capture_kind="inventory",
                mapping=mapping,
                system_id=system_id,
                source_table=collection or source,
                present_record=True,
            )
        )
    if system_id:
        extract.coverage.append(
            coverage_row(
                file_id=extract.file_id,
                observed_at=observed_at,
                system_id=system_id,
                capture_kind="inventory",
                parser=PARSER,
                source_table=collection or source,
                record_count=len(records),
            )
        )


def _parse_snapshot_bundle(extract: FileExtract, data: dict[str, Any]) -> None:
    for snap_index, snapshot in enumerate(data.get("snapshots") or [], start=1):
        if not isinstance(snapshot, dict):
            extract.rejects.append(
                Reject(
                    extract.file_id,
                    PARSER,
                    snap_index,
                    "snapshot_not_object",
                    str(snapshot)[:240],
                )
            )
            continue
        data_store = blank(snapshot.get("data_store"))
        collection = blank(snapshot.get("collection"))
        observed_at = blank(snapshot.get("captured_at")) or extract.captured_at
        records = snapshot.get("records") or []
        system_id = data_store if data_store in CANONICAL_SYSTEM_IDS else ""
        if collection == "operational_record_history":
            for record in records:
                if not isinstance(record, dict):
                    continue
                observed = blank(record.get("recorded_at")) or observed_at
                extract.observations.append(
                    observation_from_mapping(
                        file_id=extract.file_id,
                        observed_at=observed,
                        parser=PARSER,
                        capture_kind="mention",
                        mapping=record,
                        source_table=f"{data_store}.{collection}",
                    )
                )
            continue
        for record in records:
            if not isinstance(record, dict):
                continue
            mapping = dict(record)
            mapping.setdefault("system", system_id or data_store)
            if collection == "ticket_attachments":
                mapping["record_type"] = "SUPPORT_ATTACHMENT"
            extract.observations.append(
                observation_from_mapping(
                    file_id=extract.file_id,
                    observed_at=observed_at,
                    parser=PARSER,
                    capture_kind="inventory",
                    mapping=mapping,
                    system_id=system_id,
                    source_table=f"{data_store}.{collection}",
                    present_record=True,
                )
            )
        if system_id:
            extract.coverage.append(
                coverage_row(
                    file_id=extract.file_id,
                    observed_at=observed_at,
                    system_id=system_id,
                    capture_kind="inventory",
                    parser=PARSER,
                    source_table=f"{data_store}.{collection}",
                    record_count=len(records),
                )
            )


def _parse_service_exports(extract: FileExtract, data: dict[str, Any]) -> None:
    fallback = blank(data.get("exported_at")) or extract.captured_at
    exports = data.get("service_exports") or {}
    if not isinstance(exports, dict):
        extract.rejects.append(
            Reject(extract.file_id, PARSER, 0, "service_exports_not_object", "")
        )
        return
    for system_id, payload in exports.items():
        if system_id not in CANONICAL_SYSTEM_IDS or not isinstance(payload, dict):
            continue
        count = 0
        for collection, records in payload.items():
            if not isinstance(records, list):
                continue
            for record in records:
                if not isinstance(record, dict):
                    continue
                observed_at = blank(record.get("observed_at")) or fallback
                mapping = dict(record)
                mapping["system"] = system_id
                present_record = None
                if collection == "profile_lookups":
                    status = record.get("status_code")
                    present_record = status == 200 and record.get("profile") is not None
                    if status == 404:
                        present_record = False
                elif collection == "index_queries":
                    hits = record.get("hits") or {}
                    total = hits.get("total")
                    docs = hits.get("documents") or []
                    present_record = bool(total) or bool(docs)
                else:
                    present_record = True
                extract.observations.append(
                    observation_from_mapping(
                        file_id=extract.file_id,
                        observed_at=observed_at,
                        parser=PARSER,
                        capture_kind="inventory",
                        mapping=mapping,
                        system_id=system_id,
                        source_table=f"service_exports.{system_id}.{collection}",
                        present_record=present_record,
                    )
                )
                count += 1
        extract.coverage.append(
            coverage_row(
                file_id=extract.file_id,
                observed_at=fallback,
                system_id=system_id,
                capture_kind="inventory",
                parser=PARSER,
                source_table=f"service_exports.{system_id}",
                record_count=count,
            )
        )


