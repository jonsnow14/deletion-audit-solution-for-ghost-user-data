"""Identifier, result, and key-value helpers shared by evidence parsers."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from src.dictionary import (
    CANONICAL_SYSTEM_IDS,
    OBSERVATION_RESULTS,
    RESOURCE_PREFIXES_BY_NAME,
    owning_system,
    resource_prefix,
)
from src.extract.schema import Coverage, Observation

TIMESTAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
USER_RE = re.compile(r"\buser_\d+\b", re.I)
HASH_RE = re.compile(r"\b[a-fA-F0-9]{64}\b")
RESOURCE_RE = re.compile(
    r"\b("
    r"account|search|support|analytics|audit_record|backup|export|"
    r"data_flow|tombstone|legal_hold|cache|email_delivery|marketing|object"
    r")_\d+\b"
)
KV_RE = re.compile(
    r'([A-Za-z_][\w]*)=(?:"((?:\\.|[^"\\])*)"|\'([^\']*)\'|([^\s,;]+))'
)
PHONE_RE = re.compile(r"\+\d[\d \-]{6,}\d")

EMPTY_TOKENS = {"", "null", "none", "nil", "n/a", "-", "undefined"}

RECORD_TYPE_ALIASES = {
    "DATA_FLOW": "DATA_FLOW",
    "USER_PROFILE": "USER_PROFILE",
    "SEARCH_INDEX_ENTRY": "SEARCH_INDEX_ENTRY",
    "ANALYTICS_PROFILE": "ANALYTICS_PROFILE",
    "SUPPORT_MESSAGE": "SUPPORT_MESSAGE",
    "SUPPORT_ATTACHMENT": "SUPPORT_ATTACHMENT",
    "USER_EXPORT": "USER_EXPORT",
    "BACKUP_ARCHIVE": "BACKUP_ARCHIVE",
    "SECURITY_AUDIT_LOG": "SECURITY_AUDIT_LOG",
    "ACCOUNT_TOMBSTONE": "ACCOUNT_TOMBSTONE",
    "LEGAL_HOLD_RECORD": "LEGAL_HOLD_RECORD",
    "CACHE_ENTRY": "CACHE_ENTRY",
    "EMAIL_DELIVERY_LOG": "EMAIL_DELIVERY_LOG",
    "MARKETING_PROFILE": "MARKETING_PROFILE",
    "SECONDARY_IDENTIFIER": "SECONDARY_IDENTIFIER",
    "PRODUCT_TELEMETRY": "PRODUCT_TELEMETRY",
}

PREFIX_RECORD_TYPE = {
    prefix: (spec.data_category or "DATA_FLOW" if prefix == "data_flow" else spec.data_category or "")
    for prefix, spec in RESOURCE_PREFIXES_BY_NAME.items()
}
PREFIX_RECORD_TYPE["data_flow"] = "DATA_FLOW"
PREFIX_RECORD_TYPE["object"] = ""

NESTED_KEYS = ("profile", "document", "hits")


def blank(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value).strip()
    if text.lower() in EMPTY_TOKENS:
        return ""
    return text


def present(value: Any) -> bool:
    return bool(blank(value))


def parse_bool(value: Any) -> bool | None:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    text = blank(value).lower()
    if text in {"true", "1", "yes", "enabled", "active"}:
        return True
    if text in {"false", "0", "no", "disabled", "stopped", "blocked"}:
        return False
    return None


def first_timestamp(text: str, fallback: str = "") -> str:
    match = TIMESTAMP_RE.search(text)
    return match.group(0) if match else fallback


def parse_kv(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for match in KV_RE.finditer(text):
        key = match.group(1)
        if match.group(2) is not None:
            value = match.group(2).replace(r"\"", '"').replace(r"\\", "\\")
        elif match.group(3) is not None:
            value = match.group(3)
        else:
            value = match.group(4) or ""
        fields[key] = value
    return fields


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def infer_system(resource_id: str, declared: str = "") -> str:
    declared = blank(declared)
    if present(resource_id):
        try:
            owner = owning_system(resource_id)
        except (ValueError, KeyError):
            owner = None
        if owner:
            return owner
        if owner is None:
            prefix = resource_prefix(resource_id)
            if prefix == "object":
                return ""
    if declared in CANONICAL_SYSTEM_IDS:
        return declared
    return declared


def infer_record_type(resource_id: str, declared: str = "") -> str:
    declared = blank(declared)
    if declared in RECORD_TYPE_ALIASES:
        return RECORD_TYPE_ALIASES[declared]
    if present(resource_id):
        try:
            prefix = resource_prefix(resource_id)
        except ValueError:
            prefix = ""
        mapped = PREFIX_RECORD_TYPE.get(prefix, "")
        if mapped:
            return mapped
    return declared


def pick_subject(
    *,
    subject_reference: str = "",
    user_id: str = "",
    email: str = "",
    email_hash: str = "",
    phone: str = "",
    name: str = "",
) -> str:
    for value in (subject_reference, user_id, email, email_hash, phone, name):
        text = blank(value)
        if text and text.lower() != "no direct identifier":
            return text
    return ""


def classify_result(
    *,
    record_type: str,
    present_record: bool,
    has_name: bool,
    has_email: bool,
    has_phone: bool,
    has_email_hash: bool,
    has_user_id: bool,
    has_metrics: bool,
    flow_enabled: bool | None,
    restore_allowed: bool | None,
    source_result: str = "",
) -> str:
    source = blank(source_result)
    if source in OBSERVATION_RESULTS:
        return source
    if not present_record:
        return "NOT_FOUND"
    if record_type == "DATA_FLOW" or (flow_enabled is not None and record_type in {"", "DATA_FLOW"}):
        if flow_enabled is not None:
            return "ACTIVE" if flow_enabled else "DISABLED"
    if record_type == "BACKUP_ARCHIVE" or (
        restore_allowed is not None and record_type in {"", "BACKUP_ARCHIVE"}
    ):
        if restore_allowed is not None:
            return "ACTIVE" if restore_allowed else "BLOCKED"
    contact = has_name or has_email or has_phone
    pii = contact or has_email_hash
    if record_type in {"ANALYTICS_PROFILE", "PRODUCT_TELEMETRY"}:
        if contact or has_user_id:
            return "IDENTIFIABLE"
        if has_email_hash and not has_metrics:
            return "FOUND"
        if pii:
            return "IDENTIFIABLE"
        return "ANONYMIZED"
    if record_type in {"SUPPORT_MESSAGE", "EMAIL_DELIVERY_LOG"}:
        return "IDENTIFIABLE" if contact else "REDACTED"
    if record_type == "ACCOUNT_TOMBSTONE":
        return "IDENTIFIABLE" if pii else "REDACTED"
    return "FOUND"


def flatten_mapping(record: dict[str, Any]) -> dict[str, Any]:
    out = dict(record)
    profile = record.get("profile")
    if isinstance(profile, dict):
        for key, value in profile.items():
            out.setdefault(key, value)
    document = record.get("document")
    if isinstance(document, dict):
        for key, value in document.items():
            out.setdefault(key, value)
    hits = record.get("hits")
    if isinstance(hits, dict):
        out.setdefault("hit_total", hits.get("total"))
        documents = hits.get("documents") or []
        if documents and isinstance(documents[0], dict):
            for key, value in documents[0].items():
                out.setdefault(key, value)
    metrics = record.get("metrics")
    if isinstance(metrics, dict) and metrics:
        out.setdefault("has_metrics_payload", True)
    return out


def _alias(mapping: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def observation_from_mapping(
    *,
    file_id: str,
    observed_at: str,
    parser: str,
    capture_kind: str,
    mapping: dict[str, Any],
    system_id: str = "",
    resource_id: str = "",
    record_type: str = "",
    result: str = "",
    replica_role: str = "",
    source_table: str = "",
    present_record: bool | None = None,
) -> Observation:
    flat = flatten_mapping(mapping)
    resource_id = blank(resource_id) or blank(
        _alias(flat, "resource_id", "id")
    )
    system_id = infer_system(
        resource_id,
        blank(system_id) or blank(_alias(flat, "system", "data_store", "service", "origin_system")),
    )
    declared_type = blank(record_type) or blank(_alias(flat, "record_type", "category"))
    if declared_type == "SUPPORT_ATTACHMENT" or blank(flat.get("storage_class")) == "ticket_attachment":
        record_type = "SUPPORT_ATTACHMENT"
    else:
        record_type = infer_record_type(resource_id, declared_type)

    explicit_user = blank(_alias(flat, "user_id", "customer_reference"))
    subject_user = blank(_alias(flat, "subject_reference", "subject_ref"))
    if USER_RE.fullmatch(explicit_user):
        user_id = explicit_user
    elif USER_RE.fullmatch(subject_user):
        user_id = subject_user
    else:
        user_id = ""

    name = blank(
        _alias(flat, "full_name", "name", "display_name", "requester_name")
    )
    email = blank(
        _alias(
            flat,
            "email",
            "owner_email",
            "requester_email",
            "customer_email",
            "uploaded_by",
        )
    )
    phone = blank(_alias(flat, "phone", "owner_phone", "requester_phone"))
    email_hash = blank(_alias(flat, "email_hash"))
    matched = blank(
        _alias(
            flat,
            "matched_value",
            "lookup_key",
            "lookup_value",
            "match_key",
            "correlation_key",
            "query",
            "subject_selector",
            "subject_ref",
            "subject_key",
        )
    )
    if not email and EMAIL_RE.fullmatch(matched):
        email = matched
    if not email_hash and HASH_RE.fullmatch(matched):
        email_hash = matched.lower()
    if not user_id and USER_RE.fullmatch(matched):
        user_id = matched

    subject_reference = blank(
        _alias(flat, "subject_reference", "lookup_value", "subject_ref")
    )
    if not email and EMAIL_RE.fullmatch(subject_reference):
        email = subject_reference
    if not email_hash and HASH_RE.fullmatch(subject_reference):
        email_hash = subject_reference.lower()
    if not user_id and USER_RE.fullmatch(subject_reference):
        user_id = subject_reference
    if not email:
        for field in ("message_text", "message_excerpt", "body"):
            found_email = EMAIL_RE.search(blank(flat.get(field)))
            if found_email:
                email = found_email.group(0)
                break
    subject_reference = pick_subject(
        subject_reference=subject_reference,
        user_id=user_id,
        email=email,
        email_hash=email_hash,
        phone=phone,
        name=name,
    )

    flow_enabled = parse_bool(_alias(flat, "enabled", "flow_enabled"))
    restore_allowed = parse_bool(
        _alias(flat, "restore_allowed", "eligible", "restore_access")
    )
    has_metrics = bool(flat.get("has_metrics_payload")) or bool(
        isinstance(flat.get("metrics"), dict) and flat.get("metrics")
    ) or bool(flat.get("audience_cohort") and record_type == "ANALYTICS_PROFILE" and not (
        present(email) or present(name) or present(phone) or present(email_hash) or present(user_id)
    ))
    if record_type == "ANALYTICS_PROFILE" and isinstance(flat.get("recent_activity"), list):
        has_metrics = True

    if present_record is None:
        status_code = blank(_alias(flat, "status_code", "http_status"))
        rows = blank(_alias(flat, "rows"))
        hit_result = blank(_alias(flat, "result")).lower()
        hit_total = _alias(flat, "hit_total", "total_hits")
        if status_code == "404" or rows == "0":
            present_record = False
        elif hit_result in {"miss", "not_found", "empty"}:
            present_record = False
        elif hit_total is not None and blank(hit_total) in {"0"}:
            present_record = False
        elif blank(_alias(flat, "profile")) == "" and "profile" in mapping and mapping.get("profile") is None:
            present_record = status_code not in {"200", ""} if status_code else False
            if status_code == "200":
                present_record = True
            elif status_code == "404":
                present_record = False
            else:
                present_record = mapping.get("profile") is not None
        else:
            present_record = True

    has_name = present(name)
    has_email = present(email)
    has_phone = present(phone)
    has_email_hash = present(email_hash)
    has_user_id = present(user_id)
    classified = classify_result(
        record_type=record_type,
        present_record=bool(present_record),
        has_name=has_name,
        has_email=has_email,
        has_phone=has_phone,
        has_email_hash=has_email_hash,
        has_user_id=has_user_id,
        has_metrics=has_metrics,
        flow_enabled=flow_enabled,
        restore_allowed=restore_allowed,
        source_result=result or blank(_alias(flat, "result")),
    )
    if classified not in OBSERVATION_RESULTS:
        classified = "FOUND" if present_record else "NOT_FOUND"

    return Observation(
        file_id=file_id,
        observed_at=observed_at,
        system_id=system_id,
        resource_id=resource_id,
        record_type=record_type,
        result=classified,
        subject_reference=subject_reference,
        user_id=user_id,
        name=name,
        email=email,
        phone=phone,
        email_hash=email_hash,
        has_name=has_name,
        has_email=has_email,
        has_phone=has_phone,
        has_email_hash=has_email_hash,
        has_user_id=has_user_id,
        has_metrics=has_metrics,
        flow_enabled=flow_enabled,
        restore_allowed=restore_allowed,
        capture_kind=capture_kind,
        replica_role=replica_role,
        source_table=source_table,
        parser=parser,
    )


def coverage_row(
    *,
    file_id: str,
    observed_at: str,
    system_id: str,
    capture_kind: str,
    parser: str,
    replica_role: str = "",
    source_table: str = "",
    record_count: int = 0,
) -> Coverage:
    return Coverage(
        file_id=file_id,
        observed_at=observed_at,
        system_id=system_id,
        capture_kind=capture_kind,
        replica_role=replica_role,
        source_table=source_table,
        parser=parser,
        record_count=record_count,
    )


def dumps_stable(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
