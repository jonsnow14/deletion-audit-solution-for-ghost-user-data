"""Parser for the PDF evidence files.

Page text is decoded with the standard library. The evidence PDFs store
each page as ASCII85 plus Flate, and the visible strings are PDF literals.
No Poppler binary and no third-party package is required.
"""

from __future__ import annotations

import base64
import re
import zlib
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


_STREAM = re.compile(rb"stream\r?\n")
_LENGTH = re.compile(rb"/Length\s+(\d+)\s*>>\s*$", re.S)
_FILTER = re.compile(rb"/([A-Za-z0-9]+Decode)")
_TEXT_OP = re.compile(
    r"\bq\b|\bQ\b|1 0 0 1 ([0-9.]+) ([0-9.]+) cm|\(((?:\\.|[^\\)])*)\)\s*Tj"
)


def read_pdf_text(path: Path) -> str:
    data = path.read_bytes()
    pages = [_page_lines(stream) for stream in _text_streams(data)]
    return "\n".join(line for page in pages for line in page)


def _text_streams(data: bytes) -> list[bytes]:
    streams: list[bytes] = []
    for match in _STREAM.finditer(data):
        header = data[max(0, match.start() - 500) : match.start()]
        length_match = _LENGTH.search(header)
        if length_match is None:
            continue
        blob = data[match.end() : match.end() + int(length_match.group(1))]
        try:
            decoded = _decode_stream(blob, _FILTER.findall(header))
        except (ValueError, zlib.error):
            continue
        if b") Tj" in decoded or b")Tj" in decoded:
            streams.append(decoded)
    return streams


def _decode_stream(blob: bytes, filters: list[bytes]) -> bytes:
    decoded = blob
    for name in filters:
        if name == b"ASCII85Decode":
            decoded = base64.a85decode(decoded, adobe=True)
        elif name == b"FlateDecode":
            decoded = zlib.decompress(decoded)
        else:
            raise ValueError(f"unsupported PDF filter {name.decode('ascii', 'replace')}")
    return decoded


def _page_lines(stream: bytes) -> list[str]:
    content = stream.decode("latin-1")
    placed: dict[float, list[tuple[float, str]]] = {}
    tx = 0.0
    ty = 0.0
    saved: list[tuple[float, float]] = []
    for match in _TEXT_OP.finditer(content):
        token = match.group(0)
        if token == "q":
            saved.append((tx, ty))
            continue
        if token == "Q":
            tx, ty = saved.pop() if saved else (0.0, 0.0)
            continue
        if match.group(1) is not None:
            tx += float(match.group(1))
            ty += float(match.group(2))
            continue
        placed.setdefault(round(ty, 1), []).append((tx, _unescape(match.group(3))))
    lines: list[str] = []
    for y_key in sorted(placed, reverse=True):
        parts = [text for _x, text in sorted(placed[y_key]) if text]
        if parts:
            lines.append(" ".join(parts))
    return lines


def _unescape(value: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char != "\\" or index + 1 >= len(value):
            out.append(char)
            index += 1
            continue
        nxt = value[index + 1]
        named = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "(": "(", ")": ")", "\\": "\\"}
        if nxt in named:
            out.append(named[nxt])
            index += 2
            continue
        if nxt.isdigit():
            octal = nxt
            index += 2
            for _ in range(2):
                if index < len(value) and value[index].isdigit():
                    octal += value[index]
                    index += 1
                else:
                    break
            out.append(chr(int(octal, 8)))
            continue
        out.append(nxt)
        index += 2
    return "".join(out)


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
