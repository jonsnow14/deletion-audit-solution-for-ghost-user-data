"""Identifier graph of strong keys: user_id, email, email_hash, and phone."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from src.ingest import DEFAULT_DATASET

USER_RE = re.compile(r"^user_(\d+)$", re.I)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HASH_RE = re.compile(r"^[a-fA-F0-9]{64}$")


def norm_email(value: str) -> str:
    return value.strip().lower()


def norm_hash(value: str) -> str:
    return value.strip().lower()


def norm_phone(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def padded_account_id(user_id: str) -> str | None:
    match = USER_RE.fullmatch(user_id.strip())
    if match is None:
        return None
    return f"account_{int(match.group(1)):03d}"


@dataclass
class Person:
    user_id: str
    name: str = ""
    emails: set[str] = field(default_factory=set)
    hashes: set[str] = field(default_factory=set)
    phones: set[str] = field(default_factory=set)

    def add_email(self, value: str) -> None:
        text = norm_email(value)
        if text:
            self.emails.add(text)

    def add_hash(self, value: str) -> None:
        text = norm_hash(value)
        if text:
            self.hashes.add(text)

    def add_phone(self, value: str) -> None:
        text = norm_phone(value)
        if text:
            self.phones.add(text)


@dataclass
class IdentityGraph:
    persons: dict[str, Person]
    email_index: dict[str, set[str]]
    hash_index: dict[str, set[str]]
    phone_index: dict[str, set[str]]

    def person(self, user_id: str) -> Person | None:
        return self.persons.get(user_id)

    def lookup(self, value: str) -> set[str]:
        """Return user_ids matching a strong key in `value`."""
        text = value.strip()
        if not text:
            return set()
        if USER_RE.fullmatch(text):
            return {text} if text in self.persons else set()
        found: set[str] = set()
        email = norm_email(text)
        if email in self.email_index:
            found |= self.email_index[email]
        digest = norm_hash(text)
        if HASH_RE.fullmatch(digest) and digest in self.hash_index:
            found |= self.hash_index[digest]
        phone = norm_phone(text)
        if phone and phone in self.phone_index:
            found |= self.phone_index[phone]
        return found

    def resolve_request_email(self, email: str) -> list[str]:
        return sorted(self.email_index.get(norm_email(email), set()))


def _ensure_person(graph_persons: dict[str, Person], user_id: str) -> Person:
    person = graph_persons.get(user_id)
    if person is None:
        person = Person(user_id=user_id)
        graph_persons[user_id] = person
    return person


def load_identity_graph(dataset: Path | None = None) -> IdentityGraph:
    root = dataset or DEFAULT_DATASET
    persons: dict[str, Person] = {}
    with (root / "user_identities.csv").open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            person = _ensure_person(persons, row["user_id"])
            person.name = row["name"]
            person.add_email(row["email"])
            person.add_hash(row["email_hash"])
            person.add_phone(row["phone"])
    with (root / "user_audit_log.csv").open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            person = _ensure_person(persons, row["user_id"])
            field = row["field_name"]
            for value in (row["old_value"], row["new_value"]):
                if field == "email":
                    person.add_email(value)
                elif field == "email_hash":
                    person.add_hash(value)
                elif field == "phone":
                    person.add_phone(value)
    email_index: dict[str, set[str]] = {}
    hash_index: dict[str, set[str]] = {}
    phone_index: dict[str, set[str]] = {}
    for user_id, person in persons.items():
        for email in person.emails:
            email_index.setdefault(email, set()).add(user_id)
        for digest in person.hashes:
            hash_index.setdefault(digest, set()).add(user_id)
        for phone in person.phones:
            phone_index.setdefault(phone, set()).add(user_id)
    return IdentityGraph(
        persons=persons,
        email_index=email_index,
        hash_index=hash_index,
        phone_index=phone_index,
    )
