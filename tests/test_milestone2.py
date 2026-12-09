"""Milestone 2 exit checks: structured parsers, cache, reject report."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from src.dictionary import OBSERVATION_RESULTS
from src.extract.run import (
    DEFAULT_REPORT,
    collect,
    main,
)
from src.ingest import DEFAULT_DATASET


class Milestone2Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.files, cls.observations, cls.coverage, cls.rejects = collect(DEFAULT_DATASET)

    def _resource(self, file_id: str, resource_id: str):
        return [
            row
            for row in self.observations
            if row.file_id == file_id and row.resource_id == resource_id
        ]

    def test_handover_and_record_lookup_forms(self) -> None:
        account = self._resource("evidence_03", "account_4248")
        self.assertEqual(len(account), 1)
        self.assertEqual(account[0].result, "NOT_FOUND")
        self.assertEqual(account[0].system_id, "account_service")
        self.assertEqual(account[0].email, "novak.tomasz@icloud.com")
        self.assertEqual(account[0].capture_kind, "inventory")

        analytics = self._resource("evidence_03", "analytics_2034")
        self.assertEqual(analytics[0].result, "IDENTIFIABLE")

        lookup = [
            row
            for row in self.observations
            if row.file_id == "evidence_41" and row.resource_id == "account_022"
        ]
        self.assertEqual(lookup[0].result, "NOT_FOUND")
        self.assertEqual(lookup[0].parser, "log")
        self.assertEqual(lookup[0].capture_kind, "inventory")

    def test_sql_failover_keeps_account_005(self) -> None:
        rows = self._resource("evidence_54", "account_005")
        self.assertEqual({row.replica_role for row in rows}, {"failover"})
        self.assertEqual(rows[0].result, "FOUND")
        self.assertEqual(rows[0].email, "leila.haddad@yahoo.com")
        primary_ids = {
            row.resource_id
            for row in self.observations
            if row.file_id == "evidence_54" and row.replica_role == "primary"
        }
        self.assertNotIn("account_005", primary_ids)
        self.assertTrue(
            any(
                row.system_id == "account_service" and row.replica_role == "failover"
                for row in self.coverage
                if row.file_id == "evidence_54" and row.capture_kind == "inventory"
            )
        )

    def test_json_analytics_and_tombstones(self) -> None:
        anonymized = self._resource("evidence_56", "analytics_901")
        self.assertEqual(anonymized[0].result, "ANONYMIZED")
        self.assertFalse(anonymized[0].has_email)
        self.assertTrue(anonymized[0].has_metrics)

        identifiable = self._resource("evidence_56", "analytics_824")
        self.assertEqual(identifiable[0].result, "IDENTIFIABLE")

        clean = self._resource("evidence_51", "tombstone_440")
        self.assertEqual(clean[0].result, "REDACTED")
        self.assertEqual(clean[0].system_id, "identity_service")
        dirty = self._resource("evidence_51", "tombstone_9178")
        self.assertEqual(dirty[0].result, "IDENTIFIABLE")
        self.assertTrue(dirty[0].has_email)

    def test_hash_only_analytics_residue_is_found(self) -> None:
        rows = [row for row in self.observations if row.resource_id == "analytics_9914"]
        self.assertTrue(rows)
        self.assertEqual(rows[0].result, "FOUND")
        self.assertTrue(rows[0].has_email_hash)
        self.assertFalse(rows[0].has_email)

    def test_pdf_extracts_resources_without_inventing_legal_holds(self) -> None:
        legal = [row for row in self.observations if row.file_id == "evidence_27"]
        self.assertGreaterEqual(len(legal), 6)
        self.assertTrue(all(row.resource_id == "" for row in legal))
        self.assertTrue(any(row.user_id == "user_08" for row in legal))

        security = self._resource("evidence_55", "audit_record_003")
        self.assertEqual(security[0].result, "FOUND")
        self.assertEqual(security[0].user_id, "user_03")

        support = self._resource("evidence_58", "support_001")
        self.assertEqual(support[0].record_type, "SUPPORT_ATTACHMENT")
        self.assertEqual(support[0].email, "priya.raman@gmail.com")

    def test_png_consoles_parse_as_mentions(self) -> None:
        png = [item for item in self.files if item.file_kind == "png"]
        self.assertEqual(len(png), 11)
        self.assertTrue(all(item.status == "ok" and item.parser == "image" for item in png))
        image_rows = [row for row in self.observations if row.parser == "image"]
        self.assertTrue(image_rows)
        self.assertTrue(all(row.capture_kind == "mention" for row in image_rows))

    def test_results_and_systems_stay_in_vocabulary(self) -> None:
        self.assertEqual(len(self.files), 94)
        self.assertEqual(self.rejects, [])
        for row in self.observations:
            self.assertIn(row.result, OBSERVATION_RESULTS)
            self.assertIn(row.capture_kind, {"inventory", "mention"})
        self.assertGreater(len(self.observations), 2000)

    def test_committed_report_matches_a_fresh_run(self) -> None:
        code = main(["--check"])
        self.assertEqual(code, 0)
        self.assertTrue(DEFAULT_REPORT.is_file())

    def test_cache_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            code = main(
                [
                    "--dataset",
                    str(DEFAULT_DATASET),
                    "--db",
                    str(tmp_path / "observations.sqlite"),
                    "--jsonl",
                    str(tmp_path / "observations.jsonl"),
                    "--report",
                    str(tmp_path / "extract_report.md"),
                ]
            )
            self.assertEqual(code, 0)
            conn = sqlite3.connect(tmp_path / "observations.sqlite")
            try:
                count = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
                self.assertEqual(count, len(self.observations))
                files = conn.execute("SELECT COUNT(*) FROM file_extracts").fetchone()[0]
                self.assertEqual(files, 94)
            finally:
                conn.close()
            jsonl_lines = (tmp_path / "observations.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(jsonl_lines), len(self.observations))
            self.assertEqual(
                (tmp_path / "extract_report.md").read_text(encoding="utf-8"),
                DEFAULT_REPORT.read_text(encoding="utf-8"),
            )

    def test_service_export_404_is_not_found(self) -> None:
        missing = self._resource("evidence_92", "account_3136")
        self.assertEqual(missing[0].result, "NOT_FOUND")
        present = self._resource("evidence_92", "account_5334")
        self.assertEqual(present[0].result, "FOUND")
        self.assertEqual(present[0].email, "keiko.nakamura@gmail.com")


if __name__ == "__main__":
    unittest.main()
