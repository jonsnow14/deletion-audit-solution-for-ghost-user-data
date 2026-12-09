"""Milestone 7: sample scores and four extra cases through the same engine."""

from __future__ import annotations

import unittest

from src.evaluate import (
    EXPECTED_PATH,
    EXTRA_DATASET,
    load_expected,
    main,
    plan_dataset,
    score,
)
from src.ingest import DEFAULT_DATASET
from src.planner import load_sample_answers, plan_sample


class Milestone7Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sample_planned = plan_sample(DEFAULT_DATASET)
        cls.sample_answers = load_sample_answers(DEFAULT_DATASET)
        cls.extra_planned = plan_dataset(EXTRA_DATASET)
        cls.extra_expected = load_expected(EXPECTED_PATH)
        cls.sample_score = score(cls.sample_planned, cls.sample_answers)
        cls.extra_score = score(cls.extra_planned, cls.extra_expected)

    def test_sample_status_matches_and_two_sequences_differ(self) -> None:
        self.assertEqual(self.sample_score["status_hits"], self.sample_score["cases"])
        self.assertEqual(self.sample_score["cases"], 32)
        self.assertEqual(self.sample_score["sequence_exact"], 30)
        gaps = {case_id for case_id, _first, _delta, _missing in self.sample_score["gaps"]}
        self.assertEqual(gaps, {"case_18", "case_20"})

    def test_extra_cases_match_the_frozen_answers(self) -> None:
        self.assertEqual(set(self.extra_planned), set(self.extra_expected))
        for case_id, expected in self.extra_expected.items():
            self.assertEqual(self.extra_planned[case_id], expected)
        self.assertEqual(self.extra_score["sequence_exact"], 4)
        self.assertEqual(self.extra_score["status_hits"], 4)

    def test_historical_hash_deletes_the_search_row(self) -> None:
        steps = self.extra_planned["extra_01"]["steps"]
        self.assertEqual(self.extra_planned["extra_01"]["deletion_status"], "INCOMPLETE")
        self.assertEqual(steps[0]["operation"], "REPORT_REMAINING_RECORD")
        self.assertEqual(steps[0]["resource_id"], "search_901")
        self.assertEqual(steps[1]["operation"], "DELETE_RECORD")
        self.assertEqual(steps[2]["resource_id"], "account_901")
        self.assertEqual(steps[2]["operation"], "VERIFY_RECORD_ABSENT")

    def test_tombstone_and_flow_follow_the_operation_order(self) -> None:
        operations = [step["operation"] for step in self.extra_planned["extra_02"]["steps"]]
        self.assertEqual(
            operations,
            [
                "REPORT_EXPOSED_PII",
                "REPORT_ACTIVE_DATA_FLOW",
                "DISABLE_DATA_FLOW",
                "REDACT_RECORD",
                "VERIFY_RECORD_ABSENT",
                "VERIFY_RECORD_PRESENT",
                "VERIFY_RECORD_REDACTED",
                "VERIFY_DATA_FLOW_DISABLED",
            ],
        )

    def test_non_deletion_text_emits_no_steps(self) -> None:
        self.assertEqual(self.extra_planned["extra_03"]["deletion_status"], "NOT_APPLICABLE")
        self.assertEqual(self.extra_planned["extra_03"]["steps"], [])

    def test_complete_case_cites_the_fixture_file(self) -> None:
        steps = self.extra_planned["extra_04"]["steps"]
        self.assertEqual(self.extra_planned["extra_04"]["deletion_status"], "COMPLETE")
        self.assertEqual(
            [step["operation"] for step in steps],
            [
                "VERIFY_RECORD_ABSENT",
                "VERIFY_RECORD_PRESENT",
                "VERIFY_RESTORE_BLOCKED",
            ],
        )
        self.assertTrue(all(step["evidence_id"] == "evidence_x01" for step in steps))

    def test_committed_reports_match_a_fresh_run(self) -> None:
        self.assertEqual(main(["--check"]), 0)


if __name__ == "__main__":
    unittest.main()
