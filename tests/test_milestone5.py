"""Milestone 5 exit checks: sort, citation, and exact sample steps."""

from __future__ import annotations

import unittest

from src.ingest import DEFAULT_DATASET
from src.planner import (
    DEFAULT_REPORT,
    compare_answers,
    load_sample_answers,
    main,
    plan_sample,
)


def _numeric_resource(resource_id: str) -> tuple[str, int]:
    prefix, _, number = resource_id.rpartition("_")
    return (prefix, int(number))


class Milestone5Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.planned = plan_sample(DEFAULT_DATASET)
        cls.answers = load_sample_answers(DEFAULT_DATASET)

    def _assert_exact(self, case_id: str) -> None:
        self.assertEqual(
            self.planned[case_id]["deletion_status"],
            self.answers[case_id]["deletion_status"],
        )
        self.assertEqual(self.planned[case_id]["steps"], self.answers[case_id]["steps"])

    def test_case_01_cites_the_inventory_that_omits_the_account(self) -> None:
        self._assert_exact("case_01")
        step = self.planned["case_01"]["steps"][0]
        self.assertEqual(step["evidence_id"], "evidence_54")
        self.assertEqual(step["operation"], "VERIFY_RECORD_ABSENT")

    def test_case_04_cites_different_files_for_account_and_analytics(self) -> None:
        self._assert_exact("case_04")
        cited = {step["resource_id"]: step["evidence_id"] for step in self.planned["case_04"]["steps"]}
        self.assertEqual(cited["account_004"], "evidence_54")
        self.assertEqual(cited["analytics_901"], "evidence_56")

    def test_case_05_replica_is_still_present(self) -> None:
        self._assert_exact("case_05")

    def test_case_11_phase_order_matches_the_sample(self) -> None:
        self._assert_exact("case_11")
        phases = [step["phase"] for step in self.planned["case_11"]["steps"]]
        self.assertEqual(phases, sorted(phases, key=lambda phase: {"FINDING": 0, "REMEDIATION": 1, "VERIFICATION": 2}[phase]))

    def test_case_12_deletes_the_hash_residue(self) -> None:
        self._assert_exact("case_12")

    def test_case_26_complete_mix_matches(self) -> None:
        self._assert_exact("case_26")

    def test_tombstone_cases_match(self) -> None:
        self._assert_exact("case_31")
        self._assert_exact("case_32")

    def test_historical_email_cases_match(self) -> None:
        self._assert_exact("case_10")
        self._assert_exact("case_29")
        self._assert_exact("case_30")

    def test_string_and_numeric_resource_order_agree_on_the_sample(self) -> None:
        for case_id, answer in self.answers.items():
            groups: dict[tuple[str, str], list[str]] = {}
            for step in answer["steps"]:
                groups.setdefault((step["phase"], step["operation"]), []).append(step["resource_id"])
            for resource_ids in groups.values():
                self.assertEqual(resource_ids, sorted(resource_ids), case_id)
                self.assertEqual(resource_ids, sorted(resource_ids, key=_numeric_resource), case_id)

    def test_sample_matches_except_unevidenced_audits(self) -> None:
        self.assertEqual(
            compare_answers(self.planned, self.answers, ignore_unevidenced=True),
            {},
        )
        raw = compare_answers(self.planned, self.answers)
        self.assertEqual(set(raw), {"case_18", "case_20"})

    def test_committed_report_matches_a_fresh_run(self) -> None:
        code = main(["--check"])
        self.assertEqual(code, 0)
        self.assertTrue(DEFAULT_REPORT.is_file())


if __name__ == "__main__":
    unittest.main()
