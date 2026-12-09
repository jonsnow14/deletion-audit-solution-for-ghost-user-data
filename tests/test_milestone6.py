"""Milestone 6: console mentions, sample gate unchanged except known audits."""

from __future__ import annotations

import unittest

from src.extract.run import collect
from src.ingest import DEFAULT_DATASET
from src.planner import compare_answers, load_sample_answers, plan_sample


class Milestone6Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.files, cls.observations, _coverage, cls.rejects = collect(DEFAULT_DATASET)

    def _rows(self, file_id: str) -> list:
        return [row for row in self.observations if row.file_id == file_id]

    def test_eleven_consoles_are_mentions(self) -> None:
        png = [item for item in self.files if item.file_kind == "png"]
        self.assertEqual(len(png), 11)
        self.assertTrue(all(item.status == "ok" and item.parser == "image" for item in png))
        self.assertEqual(self.rejects, [])

    def test_account_console_shows_haruka(self) -> None:
        rows = {row.resource_id: row for row in self._rows("evidence_04")}
        account = rows["account_5762"]
        self.assertEqual(account.user_id, "user_11")
        self.assertEqual(account.email, "haruka.s1838@zoho.com")
        self.assertEqual(account.name, "Haruka Sato")
        self.assertTrue(account.has_phone)
        self.assertEqual(account.result, "FOUND")
        self.assertEqual(account.observed_at, "2026-09-26T11:00:00Z")
        self.assertEqual(rows["support_9538"].user_id, "user_11")

    def test_security_console_does_not_contain_the_missing_sample_audits(self) -> None:
        ids = {row.resource_id for row in self._rows("evidence_37")}
        self.assertEqual(
            ids,
            {
                "audit_record_001",
                "audit_record_002",
                "audit_record_003",
                "audit_record_004",
                "audit_record_005",
                "audit_record_006",
            },
        )
        self.assertTrue(all(row.user_id == "user_03" for row in self._rows("evidence_37")))

    def test_label_only_consoles_do_not_invent_accounts(self) -> None:
        invented = [
            row.resource_id
            for row in self._rows("evidence_42") + self._rows("evidence_46")
            if row.resource_id.startswith(("account_", "tombstone_", "audit_record_"))
        ]
        self.assertEqual(invented, [])
        self.assertEqual(self._rows("evidence_42"), [])
        self.assertEqual(self._rows("evidence_46"), [])

    def test_sample_gate_is_unchanged(self) -> None:
        planned = plan_sample(DEFAULT_DATASET)
        answers = load_sample_answers(DEFAULT_DATASET)
        self.assertEqual(
            compare_answers(planned, answers, ignore_unevidenced=True),
            {},
        )
        self.assertEqual(set(compare_answers(planned, answers)), {"case_18", "case_20"})


if __name__ == "__main__":
    unittest.main()
