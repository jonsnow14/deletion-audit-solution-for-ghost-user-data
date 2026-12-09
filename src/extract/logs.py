"""Parsers for record-lookup logs, readback traces, and noisy service logs."""

from __future__ import annotations

import json
import re
from typing import Any

from src.dictionary import CANONICAL_SYSTEM_IDS
from src.extract.common import (
    EMAIL_RE,
    HASH_RE,
    RESOURCE_RE,
    USER_RE,
    blank,
    coverage_row,
    first_timestamp,
    observation_from_mapping,
    parse_bool,
    parse_kv,
    present,
)
from src.extract.schema import FileExtract, Reject

PARSER = "log"

RECORD_LOOKUP_RE = re.compile(
    r'(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z).*event=record_lookup\b'
)

OBSERVATION_EVENTS = frozenset(
    {
        "record_lookup",
        "profile_lookup_completed",
        "index_query_completed",
        "audit_record_read_completed",
        "analytics_profile_read_completed",
        "analytics_profile_read",
        "connector_config_read_completed",
        "support_ticket_read_completed",
        "restore_policy_read_completed",
        "restore_authorization_completed",
        "restore_candidate_evaluated",
        "export_metadata_read_completed",
        "export_download_check_completed",
        "message_pii_scan",
        "attachment_pii_scan",
        "contact_lookup_completed",
        "contact_query_completed",
        "analytics_identity_scan",
        "connector_config_loaded",
        "connector_heartbeat",
        "message_read",
        "retained_order_loaded",
    }
)

SKIP_EVENTS = frozenset(
    {
        "export_started",
        "export_completed",
        "connection_acquired",
        "cache_lookup",
        "cache_refresh",
        "dependency_retry",
        "dependency_recovered",
        "consumer_lag",
        "batch_started",
        "checkpoint_saved",
        "thumbnail_failed",
        "deletion_marker_check",
        "lease_extended",
        "delivery_abandoned",
        "audit_record_query_started",
        "analytics_profile_scan_started",
        "message_scan_started",
        "attachment_scan_started",
        "restore_policy_check_started",
        "restore_policy_read_started",
        "export_download_check_started",
        "export_metadata_read_started",
        "connector_config_read_started",
        "support_ticket_read_started",
        "audit_record_read_started",
        "analytics_profile_read_started",
        "index_query_started",
        "profile_lookup_started",
        "contact_query_started",
    }
)

BRACKET_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)\s+"
    r"\[(?P<level>[^\]]+)\]\s+\[(?P<service>[^\]]+)\]\s+\[(?P<trace>[^\]]+)\]\s+"
    r"(?P<event>[A-Za-z0-9_]+):\s*(?P<rest>.*)$"
)
PIPE_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)\s+\|\s+"
    r"(?P<level>[^|]+)\|\s+(?P<service>[^|]+)\|\s+(?P<trace>[^|]+)\|\s+"
    r"(?P<event>[^|]+)\|(?P<rest>.*)$"
)
SYSLOG_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)\s+<\d+>\d+\s+\S+\s+"
    r"(?P<service>\S+)\s+(?P<trace>\S+)\s+\S+\s+\S+\s+(?P<rest>.*)$"
)

INVENTORY_ORIGINS = {
    "service_readback_logs",
    "downstream_delivery_service",
    "search_index_service",
}


def parse_log_file(extract: FileExtract, text: str, origin: str) -> None:
    capture_kind = "inventory" if origin in INVENTORY_ORIGINS else "mention"
    traces: dict[str, dict[str, str]] = {}
    systems: dict[str, int] = {}
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        fields = parse_log_line(line)
        if fields is None:
            if RESOURCE_RE.search(line):
                extract.rejects.append(
                    Reject(
                        extract.file_id,
                        PARSER,
                        line_no,
                        "unparsed_log_line",
                        line[:240],
                    )
                )
            continue
        event = blank(fields.get("event"))
        trace_id = blank(fields.get("trace_id") or fields.get("trace") or fields.get("requestId"))
        if event.endswith("_started") or event in SKIP_EVENTS:
            if trace_id:
                bag = traces.setdefault(trace_id, {})
                for key in (
                    "lookup_key",
                    "match_key",
                    "correlation_key",
                    "subject_ref",
                    "subject_reference",
                    "subject_key",
                    "subject_selector",
                ):
                    if present(fields.get(key)):
                        bag[key] = fields[key]
            continue
        if event not in OBSERVATION_EVENTS:
            if present(fields.get("resource_id")) and event:
                extract.rejects.append(
                    Reject(
                        extract.file_id,
                        PARSER,
                        line_no,
                        "unknown_log_event",
                        f"{event} {line[:200]}",
                    )
                )
            continue
        if trace_id and trace_id in traces:
            for key, value in traces[trace_id].items():
                fields.setdefault(key, value)
        resource_id = blank(fields.get("resource_id"))
        if not resource_id:
            match = RESOURCE_RE.search(line)
            resource_id = match.group(0) if match else ""
            if resource_id:
                fields["resource_id"] = resource_id
        if not resource_id:
            extract.rejects.append(
                Reject(
                    extract.file_id,
                    PARSER,
                    line_no,
                    "observation_event_missing_resource",
                    line[:240],
                )
            )
            continue
        observed_at = blank(fields.get("ts")) or first_timestamp(line, extract.captured_at)
        service = blank(fields.get("service") or fields.get("function") or fields.get("logger"))
        mapping = dict(fields)
        mapping["system"] = service if service in CANONICAL_SYSTEM_IDS else ""
        _enrich_from_event(event, mapping)
        present_record = _present_from_event(event, mapping)
        obs = observation_from_mapping(
            file_id=extract.file_id,
            observed_at=observed_at,
            parser=PARSER,
            capture_kind=capture_kind,
            mapping=mapping,
            system_id=mapping["system"],
            resource_id=resource_id,
            source_table=event,
            present_record=present_record,
        )
        extract.observations.append(obs)
        if obs.system_id:
            systems[obs.system_id] = systems.get(obs.system_id, 0) + 1
    if capture_kind == "inventory":
        for system_id, count in sorted(systems.items()):
            extract.coverage.append(
                coverage_row(
                    file_id=extract.file_id,
                    observed_at=extract.captured_at,
                    system_id=system_id,
                    capture_kind="inventory",
                    parser=PARSER,
                    source_table="readback",
                    record_count=count,
                )
            )


def parse_log_line(line: str) -> dict[str, str] | None:
    ts = first_timestamp(line)
    fields: dict[str, str] = {}
    if ts:
        fields["ts"] = ts

    json_start = line.find("{")
    if json_start != -1:
        blob = line[json_start:]
        try:
            obj = json.loads(blob)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict):
            for key, value in obj.items():
                if isinstance(value, (dict, list)):
                    continue
                fields[str(key)] = "" if value is None else str(value)

    cloud = re.search(r"\bmessage=\"((?:\\.|[^\"\\])*)\"", line)
    if cloud:
        inner = cloud.group(1).replace(r"\"", '"').replace(r"\\", "\\")
        fields.update(parse_kv(inner))
        fields.update(parse_kv(line[: cloud.start()]))
        if ts:
            fields["ts"] = ts
        return fields or None

    bracket = BRACKET_RE.match(line)
    if bracket:
        fields["service"] = bracket.group("service").strip()
        fields["trace_id"] = bracket.group("trace").strip()
        fields["event"] = bracket.group("event").strip()
        fields["level"] = bracket.group("level").strip()
        fields.update(parse_kv(bracket.group("rest")))
        return fields

    pipe = PIPE_RE.match(line)
    if pipe:
        fields["service"] = pipe.group("service").strip()
        fields["trace_id"] = pipe.group("trace").strip()
        fields["event"] = pipe.group("event").strip()
        fields["level"] = pipe.group("level").strip()
        fields.update(parse_kv(pipe.group("rest")))
        return fields

    syslog = SYSLOG_RE.match(line)
    if syslog:
        fields["service"] = syslog.group("service").strip()
        fields["trace_id"] = syslog.group("trace").strip()
        fields.update(parse_kv(syslog.group("rest")))
        return fields

    fields.update(parse_kv(line))
    if "event" in fields or "resource_id" in fields:
        return fields
    return fields if fields.get("event") else (fields if len(fields) > 1 else None)


def _enrich_from_event(event: str, mapping: dict[str, Any]) -> None:
    if event in {"message_pii_scan", "attachment_pii_scan"}:
        matched = blank(mapping.get("matched_value"))
        if EMAIL_RE.fullmatch(matched):
            mapping.setdefault("email", matched)
        if event == "attachment_pii_scan":
            mapping["record_type"] = "SUPPORT_ATTACHMENT"
        else:
            mapping["record_type"] = "SUPPORT_MESSAGE"
        mapping["result"] = "IDENTIFIABLE"
    if event == "contact_lookup_completed":
        mapping["record_type"] = "ANALYTICS_PROFILE"
        key = blank(mapping.get("correlation_key"))
        if HASH_RE.fullmatch(key):
            mapping["email_hash"] = key.lower()
        elif EMAIL_RE.fullmatch(key):
            mapping["email"] = key
    if event == "contact_query_completed":
        # A contact-index hit is a subject record to delete, not a shared message.
        mapping["record_type"] = "SUPPORT_ATTACHMENT"
        key = blank(mapping.get("lookup_key"))
        if EMAIL_RE.fullmatch(key):
            mapping["email"] = key
    if event == "analytics_identity_scan":
        mapping["record_type"] = "ANALYTICS_PROFILE"
        matched = blank(mapping.get("matched_value"))
        if EMAIL_RE.fullmatch(matched):
            mapping["email"] = matched
        mapping["result"] = "IDENTIFIABLE"
    if event in {"restore_candidate_evaluated", "restore_authorization_completed", "restore_policy_read_completed"}:
        mapping["record_type"] = "BACKUP_ARCHIVE"
        if "eligible" in mapping and "restore_allowed" not in mapping:
            mapping["restore_allowed"] = mapping["eligible"]
    if event in {"connector_config_read_completed", "connector_config_loaded", "connector_heartbeat"}:
        mapping["record_type"] = "DATA_FLOW"
    if event == "message_read":
        mapping["record_type"] = "SUPPORT_MESSAGE"
        subject = blank(mapping.get("subject_ref") or mapping.get("subject_reference"))
        if USER_RE.fullmatch(subject):
            mapping["user_id"] = subject
        elif EMAIL_RE.fullmatch(subject):
            mapping["email"] = subject
        message = blank(mapping.get("message_text"))
        found_email = EMAIL_RE.search(message)
        if found_email:
            mapping.setdefault("email", found_email.group(0))
    if event == "retained_order_loaded":
        mapping["record_type"] = "LEGAL_HOLD_RECORD"
        mapping["result"] = "FOUND"
    if event in {"export_metadata_read_completed", "export_download_check_completed"}:
        mapping["record_type"] = "USER_EXPORT"
        if "available" in mapping:
            mapping["download_available"] = mapping["available"]
    if event == "record_lookup":
        subject = blank(mapping.get("subject_reference"))
        if subject.lower() == "no direct identifier":
            mapping["subject_reference"] = ""
        elif USER_RE.fullmatch(subject):
            mapping["user_id"] = subject
        elif EMAIL_RE.fullmatch(subject):
            mapping["email"] = subject
        elif HASH_RE.fullmatch(subject):
            mapping["email_hash"] = subject.lower()


def _present_from_event(event: str, mapping: dict[str, Any]) -> bool | None:
    if event in {"message_pii_scan", "attachment_pii_scan", "analytics_identity_scan"}:
        return True
    rows = blank(mapping.get("rows"))
    status = blank(mapping.get("http_status") or mapping.get("status_code"))
    if status == "404" or rows == "0":
        return False
    result = blank(mapping.get("result")).lower()
    if event == "index_query_completed":
        if result in {"miss", "empty", "not_found"}:
            return False
        if result == "hit":
            return True
        total = blank(mapping.get("total_hits"))
        if total == "0":
            return False
    if event == "record_lookup":
        return result not in {"not_found"}
    if event == "restore_candidate_evaluated":
        return True
    if rows == "1" or status == "200":
        return True
    enabled = parse_bool(mapping.get("enabled"))
    if enabled is not None:
        return True
    restore = parse_bool(mapping.get("restore_allowed") or mapping.get("eligible"))
    if restore is not None:
        return True
    return True if present(mapping.get("resource_id")) else None
