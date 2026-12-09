"""Shared observation and reject records for evidence parsers."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


CAPTURE_KINDS = ("inventory", "mention")
REPLICA_ROLES = ("", "primary", "replica", "failover")


@dataclass(frozen=True)
class Observation:
    file_id: str
    observed_at: str
    system_id: str
    resource_id: str
    record_type: str
    result: str
    subject_reference: str
    user_id: str
    name: str
    email: str
    phone: str
    email_hash: str
    has_name: bool
    has_email: bool
    has_phone: bool
    has_email_hash: bool
    has_user_id: bool
    has_metrics: bool
    flow_enabled: bool | None
    restore_allowed: bool | None
    capture_kind: str
    replica_role: str
    source_table: str
    parser: str

    def as_dict(self) -> dict[str, object]:
        row = asdict(self)
        return row


@dataclass(frozen=True)
class Coverage:
    file_id: str
    observed_at: str
    system_id: str
    capture_kind: str
    replica_role: str
    source_table: str
    parser: str
    record_count: int

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class Reject:
    file_id: str
    parser: str
    line_no: int
    reason: str
    excerpt: str

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class FileExtract:
    file_id: str
    file_path: str
    origin: str
    captured_at: str
    file_kind: str
    sha256: str
    parser: str
    status: str
    skip_reason: str = ""
    observations: list[Observation] = field(default_factory=list)
    coverage: list[Coverage] = field(default_factory=list)
    rejects: list[Reject] = field(default_factory=list)
