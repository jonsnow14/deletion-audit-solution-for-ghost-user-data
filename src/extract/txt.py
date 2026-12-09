"""Parser for the shift-handover text snapshot."""

from __future__ import annotations

import re

from src.extract.common import coverage_row, observation_from_mapping
from src.extract.schema import FileExtract, Observation, Reject

PARSER = "handover_text"

HANDOVER_LINE = re.compile(
    r"^-\s+(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)\s+\|\s+"
    r"([a-z_]+)\s+\|\s+(\S+)\s+\|\s+(\S+)\s+\|\s+(\S+)\s+\|\s+(.+)$"
)


def parse_handover(extract: FileExtract, text: str) -> None:
    systems: dict[str, int] = {}
    observations: list[Observation] = []
    rejects: list[Reject] = []
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or not line.startswith("-"):
            continue
        match = HANDOVER_LINE.match(line)
        if match is None:
            rejects.append(
                Reject(
                    file_id=extract.file_id,
                    parser=PARSER,
                    line_no=line_no,
                    reason="unparsed_handover_line",
                    excerpt=line[:240],
                )
            )
            continue
        observed_at, system_id, resource_id, record_type, result, subject = match.groups()
        subject = subject.strip()
        mapping = {
            "system": system_id,
            "resource_id": resource_id,
            "record_type": record_type,
            "result": result,
            "subject_reference": "" if subject.lower() == "no direct identifier" else subject,
        }
        if subject.lower().startswith("user_"):
            mapping["user_id"] = subject
        observations.append(
            observation_from_mapping(
                file_id=extract.file_id,
                observed_at=observed_at,
                parser=PARSER,
                capture_kind="inventory",
                mapping=mapping,
                system_id=system_id,
                resource_id=resource_id,
                record_type=record_type,
                result=result,
                source_table="handover",
                present_record=result != "NOT_FOUND",
            )
        )
        systems[system_id] = systems.get(system_id, 0) + 1
    extract.observations.extend(observations)
    extract.rejects.extend(rejects)
    for system_id, count in sorted(systems.items()):
        extract.coverage.append(
            coverage_row(
                file_id=extract.file_id,
                observed_at=extract.captured_at,
                system_id=system_id,
                capture_kind="inventory",
                parser=PARSER,
                source_table="handover",
                record_count=count,
            )
        )
