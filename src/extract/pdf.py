"""Parser for the four PDF evidence files via pdftotext, with pdfplumber fallback."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from src.extract.common import (
    EMAIL_RE,
    PHONE_RE,
    RESOURCE_RE,
    USER_RE,
    coverage_row,
    observation_from_mapping,
)
from src.extract.schema import FileExtract, Reject

PARSER = "pdf"

LEGAL_ROW = re.compile(
    r"^\s*\d+\s+(ORD-\d+)\s*\|\s*(user_\d+)\s*\|[^|]*\|[^|]*\|[^|]*\|"
    r"\s*Retain until\s+(\d{1,2}\s+\w+\s+\d{4})",
    re.I | re.M,
)
MONTHS = {
    "jan": "01",
    "feb": "02",
    "mar": "03",
    "apr": "04",
    "may": "05",
    "jun": "06",
    "jul": "07",
    "aug": "08",
    "sep": "09",
    "oct": "10",
    "nov": "11",
    "dec": "12",
}


def parse_pdf_file(extract: FileExtract, path: Path) -> None:
    text = read_pdf_text(path)
    if not text.strip():
        extract.rejects.append(
            Reject(extract.file_id, PARSER, 0, "empty_pdf_text", path.name)
        )
        return
    name = path.name.lower()
    if "legal" in name:
        _parse_legal_register(extract, text)
    elif "security" in name or "retention_extract" in name:
        _parse_security_extract(extract, text)
    elif "delivery" in name or "correction" in name:
        _parse_support_attachment(extract, text)
    elif "account_history" in name or "statement" in name:
        _parse_account_statement(extract, text)
    else:
        extract.rejects.append(
            Reject(extract.file_id, PARSER, 0, "unrecognized_pdf", path.name)
        )


def read_pdf_text(path: Path) -> str:
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        result = subprocess.run(
            [pdftotext, "-layout", str(path), "-"],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout
    try:
        import pdfplumber
    except ImportError:
        return ""
    with pdfplumber.open(str(path)) as doc:
        return "\n".join(page.extract_text() or "" for page in doc.pages)


def _parse_legal_register(extract: FileExtract, text: str) -> None:
    rows = list(LEGAL_ROW.finditer(text))
    for match in rows:
        order_id, user_id, retain = match.groups()
        extract.observations.append(
            observation_from_mapping(
                file_id=extract.file_id,
                observed_at=extract.captured_at,
                parser=PARSER,
                capture_kind="mention",
                mapping={
                    "system": "legal_service",
                    "user_id": user_id,
                    "subject_reference": user_id,
                    "order_reference": order_id,
                    "retained_until": _date_to_iso(retain),
                    "record_type": "LEGAL_HOLD_RECORD",
                    "result": "FOUND",
                },
                system_id="legal_service",
                resource_id="",
                record_type="LEGAL_HOLD_RECORD",
                result="FOUND",
                source_table="legal_retention_register",
                present_record=True,
            )
        )
    if not rows:
        extract.rejects.append(
            Reject(extract.file_id, PARSER, 0, "legal_rows_not_found", text[:240])
        )
    extract.coverage.append(
        coverage_row(
            file_id=extract.file_id,
            observed_at=extract.captured_at,
            system_id="legal_service",
            capture_kind="mention",
            parser=PARSER,
            source_table="legal_retention_register",
            record_count=len(rows),
        )
    )


def _parse_security_extract(extract: FileExtract, text: str) -> None:
    resource_match = RESOURCE_RE.search(text)
    user_match = USER_RE.search(text)
    retain = re.search(r"retain until\s+(\d{1,2}\s+\w+\s+\d{4})", text, re.I)
    resource_id = resource_match.group(0) if resource_match else ""
    user_id = user_match.group(0) if user_match else ""
    if not resource_id:
        extract.rejects.append(
            Reject(extract.file_id, PARSER, 0, "security_resource_missing", text[:240])
        )
        return
    extract.observations.append(
        observation_from_mapping(
            file_id=extract.file_id,
            observed_at=extract.captured_at,
            parser=PARSER,
            capture_kind="mention",
            mapping={
                "system": "security_service",
                "resource_id": resource_id,
                "user_id": user_id,
                "subject_reference": user_id,
                "record_type": "SECURITY_AUDIT_LOG",
                "result": "FOUND",
                "retention_until": _date_to_iso(retain.group(1)) if retain else "",
            },
            system_id="security_service",
            resource_id=resource_id,
            record_type="SECURITY_AUDIT_LOG",
            result="FOUND",
            source_table="security_retention_extract",
            present_record=True,
        )
    )
    extract.coverage.append(
        coverage_row(
            file_id=extract.file_id,
            observed_at=extract.captured_at,
            system_id="security_service",
            capture_kind="mention",
            parser=PARSER,
            source_table="security_retention_extract",
            record_count=1,
        )
    )


def _parse_support_attachment(extract: FileExtract, text: str) -> None:
    resource_match = re.search(r"\b(support_\d+)\b", text)
    email_match = EMAIL_RE.search(text)
    phone_match = PHONE_RE.search(text)
    resource_id = resource_match.group(1) if resource_match else ""
    name_match = re.search(r"Detail\s+([A-Z][a-z]+ [A-Z][a-z]+)", text)
    if not resource_id:
        extract.rejects.append(
            Reject(extract.file_id, PARSER, 0, "support_resource_missing", text[:240])
        )
        return
    extract.observations.append(
        observation_from_mapping(
            file_id=extract.file_id,
            observed_at=extract.captured_at,
            parser=PARSER,
            capture_kind="mention",
            mapping={
                "system": "support_platform",
                "resource_id": resource_id,
                "record_type": "SUPPORT_ATTACHMENT",
                "result": "FOUND",
                "email": email_match.group(0) if email_match else "",
                "phone": phone_match.group(0) if phone_match else "",
                "name": name_match.group(1) if name_match else "",
            },
            system_id="support_platform",
            resource_id=resource_id,
            record_type="SUPPORT_ATTACHMENT",
            result="FOUND",
            source_table="support_attachment_pdf",
            present_record=True,
        )
    )


def _parse_account_statement(extract: FileExtract, text: str) -> None:
    user_match = USER_RE.search(text)
    email_match = EMAIL_RE.search(text)
    extract.observations.append(
        observation_from_mapping(
            file_id=extract.file_id,
            observed_at=extract.captured_at,
            parser=PARSER,
            capture_kind="mention",
            mapping={
                "system": "account_service",
                "user_id": user_match.group(0) if user_match else "",
                "email": email_match.group(0) if email_match else "",
                "record_type": "USER_PROFILE",
                "result": "FOUND",
            },
            system_id="account_service",
            resource_id="",
            record_type="USER_PROFILE",
            result="FOUND",
            source_table="account_history_statement",
            present_record=True,
        )
    )


def _date_to_iso(value: str) -> str:
    parts = value.strip().split()
    if len(parts) != 3:
        return value
    day, month, year = parts
    month_num = MONTHS.get(month[:3].lower())
    if not month_num:
        return value
    return f"{year}-{month_num}-{int(day):02d}T23:59:59Z"
