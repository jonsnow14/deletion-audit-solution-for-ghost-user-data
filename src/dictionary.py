"""Frozen vocabulary for the deletion-audit engine."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CanonicalSystem:
    system_id: str
    resource_prefixes: tuple[str, ...]
    data_categories: tuple[str, ...]
    note: str


@dataclass(frozen=True)
class ActivitySystem:
    name: str
    role: str
    canonical_system_id: str | None
    note: str


@dataclass(frozen=True)
class ResourcePrefix:
    prefix: str
    system_id: str | None
    data_category: str | None
    required_action: str | None
    rule_ids: tuple[str, ...]
    note: str


@dataclass(frozen=True)
class EvidenceOrigin:
    origin: str
    role: str
    system_id: str | None
    note: str


@dataclass(frozen=True)
class NonDeletionCase:
    case_id: str
    label: str
    phrase: str


CANONICAL_SYSTEMS: tuple[CanonicalSystem, ...] = (
    CanonicalSystem(
        "account_service",
        ("account",),
        ("USER_PROFILE",),
        "Customer account profile. Replicas stay on this system_id.",
    ),
    CanonicalSystem(
        "search_service",
        ("search",),
        ("SEARCH_INDEX_ENTRY",),
        "Search index documents.",
    ),
    CanonicalSystem(
        "analytics_platform",
        ("analytics",),
        ("ANALYTICS_PROFILE",),
        "Analytics profiles. An identifier residue is deleted rather than anonymized.",
    ),
    CanonicalSystem(
        "support_platform",
        ("support",),
        ("SUPPORT_MESSAGE", "SUPPORT_ATTACHMENT"),
        "Support messages are redacted. Subject-only attachments are deleted.",
    ),
    CanonicalSystem(
        "export_service",
        ("export",),
        ("USER_EXPORT",),
        "User export jobs. Create-export events target object_store.",
    ),
    CanonicalSystem(
        "backup_service",
        ("backup",),
        ("BACKUP_ARCHIVE",),
        "Backup archives are retained. Remediation blocks restore.",
    ),
    CanonicalSystem(
        "integration_service",
        ("data_flow",),
        (),
        "Connectors that can copy a person. Treatment is disable, not a deletion rule.",
    ),
    CanonicalSystem(
        "security_service",
        ("audit_record",),
        ("SECURITY_AUDIT_LOG",),
        "Security audit rows. Retain events are targeted at archive_service.",
    ),
    CanonicalSystem(
        "identity_service",
        ("tombstone",),
        ("ACCOUNT_TOMBSTONE",),
        "Account tombstones. user_id may remain. Name, email, phone, and email hash may not.",
    ),
    CanonicalSystem(
        "cache_service",
        ("cache",),
        ("CACHE_ENTRY",),
        "Cache entries.",
    ),
    CanonicalSystem(
        "email_delivery_service",
        ("email_delivery",),
        ("EMAIL_DELIVERY_LOG",),
        "Delivery logs that contain an email address are redacted.",
    ),
    CanonicalSystem(
        "marketing_platform",
        ("marketing",),
        ("MARKETING_PROFILE",),
        "Marketing profiles.",
    ),
    CanonicalSystem(
        "legal_service",
        ("legal_hold",),
        ("LEGAL_HOLD_RECORD",),
        "Legal-hold records. A name in the legal PDF is not by itself a legal_hold resource.",
    ),
)

# Roles: canonical, actor, replica, store_alias, process, observed_store.
ACTIVITY_SYSTEMS: tuple[ActivitySystem, ...] = (
    ActivitySystem("account_service", "canonical", "account_service", "Account store."),
    ActivitySystem(
        "account_failover_replica",
        "replica",
        "account_service",
        "Failover copy of account rows.",
    ),
    ActivitySystem(
        "account_replication_cluster",
        "replica",
        "account_service",
        "Replication target for account rows.",
    ),
    ActivitySystem("analytics_platform", "canonical", "analytics_platform", "Analytics store."),
    ActivitySystem(
        "archive_service",
        "store_alias",
        "security_service",
        "Retain target for audit_record rows. Steps use security_service.",
    ),
    ActivitySystem("backup_service", "canonical", "backup_service", "Backup store."),
    ActivitySystem("cache_service", "canonical", "cache_service", "Cache store."),
    ActivitySystem(
        "data_catalog",
        "actor",
        None,
        "Emits LINK_RESOURCE_IDENTITY.",
    ),
    ActivitySystem(
        "deletion_worker",
        "actor",
        None,
        "Claims deletes, redacts, anonymizes, flow changes, and restore blocks.",
    ),
    ActivitySystem(
        "email_delivery_service",
        "canonical",
        "email_delivery_service",
        "Delivery-log store.",
    ),
    ActivitySystem("export_service", "canonical", "export_service", "Export job store."),
    ActivitySystem("identity_service", "canonical", "identity_service", "Tombstone store."),
    ActivitySystem(
        "integration_service",
        "canonical",
        "integration_service",
        "Connector and data-flow store.",
    ),
    ActivitySystem("legal_service", "canonical", "legal_service", "Legal-hold store."),
    ActivitySystem("marketing_platform", "canonical", "marketing_platform", "Marketing store."),
    ActivitySystem(
        "notification_service",
        "actor",
        None,
        "Sends mail into email_delivery_service.",
    ),
    ActivitySystem(
        "object_storage",
        "observed_store",
        None,
        "Console origin and the object_ catalog link. Not a step system.",
    ),
    ActivitySystem(
        "object_store",
        "store_alias",
        "export_service",
        "Blob target of CREATE_EXPORT. Steps for export ids use export_service.",
    ),
    ActivitySystem(
        "privacy_case_management",
        "process",
        None,
        "Queue that receives CLASSIFY_REQUEST. The resource id is still an account.",
    ),
    ActivitySystem(
        "privacy_intake",
        "actor",
        None,
        "Emits CLASSIFY_REQUEST.",
    ),
    ActivitySystem(
        "profile_service",
        "actor",
        None,
        "Writes profile preference updates onto account resources.",
    ),
    ActivitySystem("search_service", "canonical", "search_service", "Search index."),
    ActivitySystem("security_service", "canonical", "security_service", "Security audit store."),
    ActivitySystem("support_platform", "canonical", "support_platform", "Support store."),
)

RESOURCE_PREFIXES: tuple[ResourcePrefix, ...] = (
    ResourcePrefix(
        "account",
        "account_service",
        "USER_PROFILE",
        "DELETE",
        ("rule_01",),
        "Account profile.",
    ),
    ResourcePrefix(
        "analytics",
        "analytics_platform",
        "ANALYTICS_PROFILE",
        "ANONYMIZE",
        ("rule_07",),
        "Attributable profile is anonymized. A hash-only residue with no statistical payload is deleted.",
    ),
    ResourcePrefix(
        "audit_record",
        "security_service",
        "SECURITY_AUDIT_LOG",
        "RETAIN",
        ("rule_12",),
        "Retained while inside the supplied retention window.",
    ),
    ResourcePrefix(
        "backup",
        "backup_service",
        "BACKUP_ARCHIVE",
        "RETAIN",
        ("rule_14",),
        "Archive stays. Block restore when restore is still allowed.",
    ),
    ResourcePrefix(
        "cache",
        "cache_service",
        "CACHE_ENTRY",
        "DELETE",
        ("rule_04",),
        "Cache entry.",
    ),
    ResourcePrefix(
        "data_flow",
        "integration_service",
        None,
        "DISABLE",
        (),
        "Enabled flow that can copy this person. Not a deletion_rules category.",
    ),
    ResourcePrefix(
        "email_delivery",
        "email_delivery_service",
        "EMAIL_DELIVERY_LOG",
        "REDACT",
        ("rule_11",),
        "Redact when the log contains an email address.",
    ),
    ResourcePrefix(
        "export",
        "export_service",
        "USER_EXPORT",
        "DELETE",
        ("rule_09",),
        "User export.",
    ),
    ResourcePrefix(
        "legal_hold",
        "legal_service",
        "LEGAL_HOLD_RECORD",
        "RETAIN",
        ("rule_13",),
        "Retained while the supplied hold is active.",
    ),
    ResourcePrefix(
        "marketing",
        "marketing_platform",
        "MARKETING_PROFILE",
        "DELETE",
        ("rule_10",),
        "Marketing profile.",
    ),
    ResourcePrefix(
        "object",
        None,
        None,
        None,
        (),
        "Single catalog link object_19 on object_storage. Not a sample step id.",
    ),
    ResourcePrefix(
        "search",
        "search_service",
        "SEARCH_INDEX_ENTRY",
        "DELETE",
        ("rule_03",),
        "Search document.",
    ),
    ResourcePrefix(
        "support",
        "support_platform",
        "SUPPORT_MESSAGE",
        "REDACT",
        ("rule_05", "rule_06"),
        "Message with shared context is redacted. Subject-only attachment is SUPPORT_ATTACHMENT and is deleted. Index updates may target search_service. The owning system stays support_platform.",
    ),
    ResourcePrefix(
        "tombstone",
        "identity_service",
        "ACCOUNT_TOMBSTONE",
        "REDACT",
        ("rule_15",),
        "Stable user_id stays. Direct identifiers are removed.",
    ),
)

# Categories in deletion_rules.csv that have no resource prefix in system_activity.
UNPREFIXED_CATEGORIES: tuple[tuple[str, str, str, str], ...] = (
    (
        "SECONDARY_IDENTIFIER",
        "rule_02",
        "DELETE",
        "Always deleted. No activity prefix. Attach only when a file names the category.",
    ),
    (
        "PRODUCT_TELEMETRY",
        "rule_08",
        "ANONYMIZE",
        "Anonymize while attributable. No activity prefix. May sit on analytics_platform when a file says so.",
    ),
)

DELETION_RULES: tuple[tuple[str, str, str, str], ...] = (
    ("rule_01", "USER_PROFILE", "Always", "DELETE"),
    ("rule_02", "SECONDARY_IDENTIFIER", "Always", "DELETE"),
    ("rule_03", "SEARCH_INDEX_ENTRY", "Always", "DELETE"),
    ("rule_04", "CACHE_ENTRY", "Always", "DELETE"),
    (
        "rule_05",
        "SUPPORT_MESSAGE",
        "Conversation contains shared customer, agent, or order context that must be retained",
        "REDACT",
    ),
    (
        "rule_06",
        "SUPPORT_ATTACHMENT",
        "Attachment belongs only to the deletion subject",
        "DELETE",
    ),
    (
        "rule_07",
        "ANALYTICS_PROFILE",
        "Record is still attributable to a user",
        "ANONYMIZE",
    ),
    (
        "rule_08",
        "PRODUCT_TELEMETRY",
        "Record is still attributable to a user",
        "ANONYMIZE",
    ),
    ("rule_09", "USER_EXPORT", "Always", "DELETE"),
    ("rule_10", "MARKETING_PROFILE", "Always", "DELETE"),
    (
        "rule_11",
        "EMAIL_DELIVERY_LOG",
        "Log contains a user email address",
        "REDACT",
    ),
    (
        "rule_12",
        "SECURITY_AUDIT_LOG",
        "Record is within the supplied retention period",
        "RETAIN",
    ),
    (
        "rule_13",
        "LEGAL_HOLD_RECORD",
        "A supplied legal hold is active",
        "RETAIN",
    ),
    ("rule_14", "BACKUP_ARCHIVE", "Restore access can be blocked", "RETAIN"),
    (
        "rule_15",
        "ACCOUNT_TOMBSTONE",
        "Account is deleted and only a stable internal user_id is needed to preserve references to retained records",
        "REDACT",
    ),
)

EVIDENCE_ORIGINS: tuple[EvidenceOrigin, ...] = (
    EvidenceOrigin(
        "account_admin_portal",
        "admin_console",
        "account_service",
        "Account admin screenshot.",
    ),
    EvidenceOrigin(
        "account_history_service",
        "canonical",
        "account_service",
        "Account history PDF.",
    ),
    EvidenceOrigin("analytics_platform", "canonical", "analytics_platform", "Analytics evidence."),
    EvidenceOrigin("backup_service", "canonical", "backup_service", "Backup console."),
    EvidenceOrigin(
        "central_observability_export",
        "observability_log",
        None,
        "Multi-service logs. A line is a mention, not an inventory.",
    ),
    EvidenceOrigin(
        "customer_account_failover_replica_capture",
        "replica_capture",
        "account_service",
        "Account failover SQL snapshot.",
    ),
    EvidenceOrigin(
        "customer_account_service",
        "snapshot_bundle",
        None,
        "Shift handover with per-line systems. Origin name is the emitting desk.",
    ),
    EvidenceOrigin(
        "customer_data_failover_replica_capture",
        "replica_capture",
        None,
        "Multi-table failover SQL snapshot.",
    ),
    EvidenceOrigin(
        "customer_data_inventory_capture",
        "inventory_capture",
        None,
        "SQL inventory. Omission of a known id can prove absence for the systems the file inventories.",
    ),
    EvidenceOrigin(
        "customer_data_read_replica_capture",
        "replica_capture",
        None,
        "Multi-table read replica.",
    ),
    EvidenceOrigin(
        "customer_data_regional_replicas_capture",
        "replica_capture",
        None,
        "Multi-table regional replicas.",
    ),
    EvidenceOrigin(
        "customer_data_reporting_replica_capture",
        "replica_capture",
        None,
        "Multi-table reporting replica.",
    ),
    EvidenceOrigin(
        "customer_export_service",
        "service_export",
        None,
        "Shared lookup-record export. Export jobs use origin export_service.",
    ),
    EvidenceOrigin(
        "customer_search_primary_capture",
        "primary_capture",
        "search_service",
        "Search primary SQL snapshot.",
    ),
    EvidenceOrigin(
        "downstream_delivery_service",
        "readback_log",
        None,
        "Record-lookup log across systems. Origin name is the emitting service.",
    ),
    EvidenceOrigin("export_service", "canonical", "export_service", "Export evidence."),
    EvidenceOrigin("identity_service", "canonical", "identity_service", "Deleted-account reference."),
    EvidenceOrigin(
        "integration_admin",
        "admin_console",
        "integration_service",
        "Connector console.",
    ),
    EvidenceOrigin(
        "integration_management_service",
        "service_export",
        None,
        "Shared lookup-record export. Origin name is the emitting service.",
    ),
    EvidenceOrigin(
        "legal_retention_service",
        "canonical",
        "legal_service",
        "Legal retention register. A listed user is not a legal_hold resource id.",
    ),
    EvidenceOrigin("marketing_platform", "canonical", "marketing_platform", "Marketing console."),
    EvidenceOrigin(
        "object_storage",
        "observed_store",
        None,
        "Object storage browser. Not a step system.",
    ),
    EvidenceOrigin(
        "records_assurance_snapshot_bundle",
        "snapshot_bundle",
        None,
        "Multi-system JSON snapshot bundle.",
    ),
    EvidenceOrigin("search_index_admin", "admin_console", "search_service", "Search console."),
    EvidenceOrigin(
        "search_index_service",
        "readback_log",
        None,
        "Record-lookup log across systems. Origin name is the emitting service.",
    ),
    EvidenceOrigin(
        "security_audit_service",
        "service_export",
        None,
        "Lookup-record export of account profiles and security rows.",
    ),
    EvidenceOrigin("security_service", "canonical", "security_service", "Security evidence."),
    EvidenceOrigin(
        "service_readback_logs",
        "readback_log",
        None,
        "Resource lookup readbacks. A batch can be an inventory of the systems it declares.",
    ),
    EvidenceOrigin(
        "service_resource_export",
        "service_export",
        None,
        "Multi-system service export.",
    ),
    EvidenceOrigin("support_platform", "canonical", "support_platform", "Support evidence."),
)

EVENT_TYPES: dict[str, str] = {
    "ANONYMIZE_RECORD": "Claim that a record was anonymized.",
    "BLOCK_RESTORE": "Claim that restore from a backup was blocked.",
    "CHECK_DATA_FLOW": "Check whether a connector can still copy the person.",
    "CHECK_RESTORE_ACCESS": "Check whether a backup can still be restored.",
    "CLASSIFY_REQUEST": "Privacy intake classification of the request text.",
    "CREATE_EXPORT": "Export job created.",
    "DELETE_RECORD": "Claim that a record was deleted.",
    "DISABLE_DATA_FLOW": "Claim that a data flow was disabled.",
    "INDEX_RECORD": "Push a record into the search index.",
    "LINK_RESOURCE_IDENTITY": "Catalog link between a resource and an identity.",
    "REDACT_RECORD": "Claim that direct identifiers were removed.",
    "REFRESH_CACHE": "Cache refresh.",
    "RESTORE_BACKUP": "A backup restore ran.",
    "RETAIN_RECORD": "Claim that a record was kept under retention.",
    "SEND_EMAIL": "Transactional email delivery.",
    "SYNC_RECORD": "Copy or refresh a record into another system.",
    "UPDATE_RECORD": "Claim that a record was updated.",
}

OBSERVATION_RESULTS: tuple[str, ...] = (
    "FOUND",
    "NOT_FOUND",
    "IDENTIFIABLE",
    "ANONYMIZED",
    "REDACTED",
    "ACTIVE",
    "BLOCKED",
    "DISABLED",
)

REPORTED_RESULTS: tuple[str, ...] = ("FAILED", "PARTIAL", "SUCCESS")
REPORTED_STATUSES: tuple[str, ...] = ("COMPLETE", "NOT_STARTED", "PARTIALLY_COMPLETE")
DELETION_STATUSES: tuple[str, ...] = ("COMPLETE", "INCOMPLETE", "NOT_APPLICABLE")
AUDIT_FIELDS: tuple[str, ...] = ("email", "email_hash", "phone")
FILE_KINDS: tuple[str, ...] = ("json", "log", "pdf", "png", "sql", "txt")

CSV_COLUMNS: dict[str, tuple[str, ...]] = {
    "deletion_requests.csv": (
        "case_id",
        "email",
        "requested_at",
        "reported_status",
        "reported_at",
        "audit_at",
        "request_text",
    ),
    "sample_deletion_requests.csv": (
        "case_id",
        "email",
        "requested_at",
        "reported_status",
        "reported_at",
        "audit_at",
        "request_text",
    ),
    "sample_output.csv": ("case_id", "deletion_status", "steps_json"),
    "user_identities.csv": (
        "user_id",
        "name",
        "email",
        "phone",
        "email_hash",
        "updated_at",
    ),
    "user_audit_log.csv": (
        "audit_id",
        "user_id",
        "event_time",
        "field_name",
        "old_value",
        "new_value",
    ),
    "system_activity.csv": (
        "activity_id",
        "event_time",
        "event_type",
        "source_system",
        "target_system",
        "resource_id",
        "reported_result",
        "details",
    ),
    "deletion_rules.csv": ("rule_id", "data_category", "condition", "required_action"),
    "evidence_files.csv": ("file_id", "file_path", "origin", "captured_at"),
    "output.csv": ("case_id", "deletion_status", "steps_json"),
}

NON_DELETION_CASES: tuple[NonDeletionCase, ...] = (
    NonDeletionCase("case_533", "phone_update", "leave the account active"),
    NonDeletionCase("case_534", "marketing_opt_out", "not asking for deletion"),
    NonDeletionCase("case_535", "data_export", "keep the account as it is"),
    NonDeletionCase("case_536", "login_help", "do not close the account"),
    NonDeletionCase("case_537", "name_correction", "without removing any of my records"),
    NonDeletionCase("case_538", "marketing_lists_only", "marketing lists only"),
    NonDeletionCase("case_539", "access_request", "not a request to erase"),
    NonDeletionCase(
        "case_540",
        "invoice_copy",
        "leave my profile and purchase history in place",
    ),
    NonDeletionCase("case_541", "email_change", "i want to continue using the service"),
    NonDeletionCase(
        "case_542",
        "information_copy",
        "don't delete or change anything",
    ),
)

CANONICAL_SYSTEM_IDS: frozenset[str] = frozenset(s.system_id for s in CANONICAL_SYSTEMS)
ACTIVITY_SYSTEMS_BY_NAME: dict[str, ActivitySystem] = {s.name: s for s in ACTIVITY_SYSTEMS}
RESOURCE_PREFIXES_BY_NAME: dict[str, ResourcePrefix] = {p.prefix: p for p in RESOURCE_PREFIXES}
EVIDENCE_ORIGINS_BY_NAME: dict[str, EvidenceOrigin] = {o.origin: o for o in EVIDENCE_ORIGINS}
NON_DELETION_BY_ID: dict[str, NonDeletionCase] = {c.case_id: c for c in NON_DELETION_CASES}

ORIGIN_ROLES: frozenset[str] = frozenset(
    {
        "admin_console",
        "canonical",
        "inventory_capture",
        "observability_log",
        "observed_store",
        "primary_capture",
        "readback_log",
        "replica_capture",
        "service_export",
        "snapshot_bundle",
    }
)
ACTIVITY_ROLES: frozenset[str] = frozenset(
    {"actor", "canonical", "observed_store", "process", "replica", "store_alias"}
)


def resource_prefix(resource_id: str) -> str:
    """Return the prefix of `account_001` or `email_delivery_354`."""
    prefix, _, suffix = resource_id.rpartition("_")
    if not prefix or not suffix.isdigit():
        raise ValueError(f"resource id {resource_id!r} has no numeric suffix")
    return prefix


def owning_system(resource_id: str) -> str | None:
    """Step system for a resource id, or None for the unowned `object_` prefix."""
    spec = RESOURCE_PREFIXES_BY_NAME.get(resource_prefix(resource_id))
    if spec is None:
        raise KeyError(resource_id)
    return spec.system_id


def matching_non_deletion(request_text: str) -> list[str]:
    """Case ids whose frozen phrase occurs in `request_text`."""
    lowered = request_text.lower()
    return [case.case_id for case in NON_DELETION_CASES if case.phrase in lowered]


def _validate() -> None:
    if len(CANONICAL_SYSTEM_IDS) != len(CANONICAL_SYSTEMS):
        raise RuntimeError("duplicate canonical system_id")
    if len(ACTIVITY_SYSTEMS_BY_NAME) != len(ACTIVITY_SYSTEMS):
        raise RuntimeError("duplicate activity system name")
    if len(RESOURCE_PREFIXES_BY_NAME) != len(RESOURCE_PREFIXES):
        raise RuntimeError("duplicate resource prefix")
    if len(EVIDENCE_ORIGINS_BY_NAME) != len(EVIDENCE_ORIGINS):
        raise RuntimeError("duplicate evidence origin")
    if len(NON_DELETION_BY_ID) != len(NON_DELETION_CASES):
        raise RuntimeError("duplicate non-deletion case id")

    prefixes_seen: dict[str, str] = {}
    for system in CANONICAL_SYSTEMS:
        for prefix in system.resource_prefixes:
            spec = RESOURCE_PREFIXES_BY_NAME.get(prefix)
            if spec is None or spec.system_id != system.system_id:
                raise RuntimeError(f"{prefix} is not owned by {system.system_id}")
            prefixes_seen[prefix] = system.system_id
    for spec in RESOURCE_PREFIXES:
        if spec.system_id is None:
            continue
        if spec.system_id not in CANONICAL_SYSTEM_IDS:
            raise RuntimeError(f"{spec.prefix} points at unknown {spec.system_id}")
        if spec.prefix not in prefixes_seen:
            raise RuntimeError(f"{spec.prefix} is missing from canonical systems")
    for system in ACTIVITY_SYSTEMS:
        if system.role not in ACTIVITY_ROLES:
            raise RuntimeError(f"bad role {system.role} on {system.name}")
        if system.role == "canonical" and system.canonical_system_id != system.name:
            raise RuntimeError(f"{system.name} is canonical under another id")
        if system.canonical_system_id is not None and system.canonical_system_id not in CANONICAL_SYSTEM_IDS:
            raise RuntimeError(f"{system.name} aliases unknown {system.canonical_system_id}")
    for origin in EVIDENCE_ORIGINS:
        if origin.role not in ORIGIN_ROLES:
            raise RuntimeError(f"bad origin role {origin.role}")
        if origin.system_id is not None and origin.system_id not in CANONICAL_SYSTEM_IDS:
            raise RuntimeError(f"{origin.origin} points at unknown {origin.system_id}")
    rule_ids = [row[0] for row in DELETION_RULES]
    if len(rule_ids) != len(set(rule_ids)):
        raise RuntimeError("duplicate deletion rule id")


_validate()
