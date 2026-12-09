"""Milestone 4 exit checks: state at audit_at and lifecycle steps."""

from __future__ import annotations

import json
import unittest
from collections import Counter

from src.extract.run import collect
from src.ingest import DEFAULT_DATASET, read_csv
from src.link import CaseLinks, link_cases
from src.policy import (
    DEFAULT_REPORT,
    audit_case,
    audit_cases,
    compare_audits,
    main,
)
from src.timeline import views_for_case


class Milestone4Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.files, cls.observations, cls.coverage, cls.rejects = collect(DEFAULT_DATASET)
        cls.linked = {item.case_id: item for item in link_cases(DEFAULT_DATASET, sample_only=True)}
        cls.audits = {
            item.case_id: item
            for item in audit_cases(DEFAULT_DATASET, sample_only=True)
        }
        cls.expected_rows = {
            row["case_id"]: row for row in read_csv(DEFAULT_DATASET / "sample_output.csv")
        }

    def _keys(self, case_id: str) -> Counter[tuple[str, str, str, str, str]]:
        return Counter(step.key() for step in self.audits[case_id].steps)

    def _expected(self, case_id: str) -> Counter[tuple[str, str, str, str, str]]:
        steps = json.loads(self.expected_rows[case_id]["steps_json"])
        return Counter(
            (step["phase"], step["operation"], step["system_id"], step["resource_id"], step["state"])
            for step in steps
        )

    def test_inventory_omission_marks_account_absent(self) -> None:
        views = {
            view.resource_id: view
            for view in views_for_case(
                self.linked["case_01"],
                self.observations,
                self.coverage,
            )
        }
        self.assertEqual(views["account_001"].result, "OMITTED")
        self.assertEqual(self.audits["case_01"].deletion_status, "COMPLETE")
        self.assertEqual(
            self._keys("case_01"),
            Counter({
                ("VERIFICATION", "VERIFY_RECORD_ABSENT", "account_service", "account_001", "ABSENT"): 1
            }),
        )

    def test_failover_replica_keeps_account_present(self) -> None:
        views = {
            view.resource_id: view
            for view in views_for_case(
                self.linked["case_05"],
                self.observations,
                self.coverage,
            )
        }
        self.assertEqual(views["account_005"].result, "FOUND")
        self.assertEqual(self.audits["case_05"].deletion_status, "INCOMPLETE")
        self.assertEqual(
            self._keys("case_05"),
            self._expected("case_05"),
        )

    def test_hash_only_analytics_is_deleted(self) -> None:
        keys = self._keys("case_12")
        self.assertIn(
            ("FINDING", "REPORT_REMAINING_RECORD", "analytics_platform", "analytics_9914", "PRESENT"),
            keys,
        )
        self.assertNotIn(
            ("REMEDIATION", "ANONYMIZE_RECORD", "analytics_platform", "analytics_9914", "ANONYMIZED"),
            keys,
        )
        self.assertEqual(keys, self._expected("case_12"))

    def test_contact_index_support_is_deleted(self) -> None:
        self.assertEqual(self._keys("case_10"), self._expected("case_10"))
        self.assertIn(
            ("REMEDIATION", "DELETE_RECORD", "support_platform", "support_002", "ABSENT"),
            self._keys("case_10"),
        )

    def test_later_readback_beats_an_earlier_found_row(self) -> None:
        views = {
            view.resource_id: view
            for view in views_for_case(
                self.linked["case_26"],
                self.observations,
                self.coverage,
            )
        }
        self.assertEqual(views["account_5684"].result, "NOT_FOUND")
        self.assertEqual(self.audits["case_26"].deletion_status, "COMPLETE")
        self.assertEqual(self._keys("case_26"), self._expected("case_26"))

    def test_tombstone_redact_versus_clean(self) -> None:
        self.assertEqual(self.audits["case_31"].deletion_status, "COMPLETE")
        self.assertEqual(self._keys("case_31"), self._expected("case_31"))
        self.assertEqual(self.audits["case_32"].deletion_status, "INCOMPLETE")
        self.assertEqual(self._keys("case_32"), self._expected("case_32"))

    def test_sample_step_multisets_match(self) -> None:
        self.assertEqual(compare_audits(list(self.audits.values()), DEFAULT_DATASET), {})
        for case_id, row in self.expected_rows.items():
            self.assertEqual(self.audits[case_id].deletion_status, row["deletion_status"])

    def test_non_deletion_request_is_not_applicable(self) -> None:
        link = CaseLinks(
            case_id="case_533",
            user_id="user_533",
            request_email="person@example.com",
            reported_at="2026-03-01T12:00:00Z",
            audit_at="2026-03-30T12:00:00Z",
            reported_status="COMPLETE",
            request_text="Please leave the account active and only update the phone.",
        )
        audit = audit_case(link, self.observations, self.coverage)
        self.assertEqual(audit.deletion_status, "NOT_APPLICABLE")
        self.assertEqual(audit.steps, ())

    def test_committed_report_matches_a_fresh_run(self) -> None:
        code = main(["--check"])
        self.assertEqual(code, 0)
        self.assertTrue(DEFAULT_REPORT.is_file())


if __name__ == "__main__":
    unittest.main()
