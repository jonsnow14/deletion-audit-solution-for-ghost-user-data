"""Milestone 8: 518-row output.csv and activity citations with no file."""

from __future__ import annotations

import json
import unittest

from src.ingest import DEFAULT_DATASET
from src.submit import DEFAULT_OUTPUT, load_output, main, validate_output


WORKER_ONLY = {
    "case_98": "legal_hold_668",
    "case_206": "analytics_8037",
    "case_274": "legal_hold_1745",
    "case_308": "analytics_061",
    "case_412": "analytics_4651",
    "case_506": "analytics_5893",
}


class Milestone8Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not DEFAULT_OUTPUT.is_file():
            raise AssertionError("output.csv is missing; run python3 -m src.submit")
        cls.rows = load_output(DEFAULT_OUTPUT)
        cls.by_id = {row["case_id"]: row for row in cls.rows}

    def test_output_matches_the_submission_contract(self) -> None:
        self.assertEqual(main(["--check"]), 0)
        self.assertEqual(validate_output(DEFAULT_DATASET, self.rows), [])
        self.assertEqual(len(self.rows), 518)

    def test_worker_only_resources_are_steps(self) -> None:
        for case_id, resource_id in WORKER_ONLY.items():
            steps = json.loads(self.by_id[case_id]["steps_json"])
            resources = {step["resource_id"] for step in steps}
            self.assertIn(resource_id, resources, case_id)

    def test_non_deletion_requests_have_no_steps(self) -> None:
        for case_id in [f"case_{number}" for number in range(533, 543)]:
            row = self.by_id[case_id]
            self.assertEqual(row["deletion_status"], "NOT_APPLICABLE")
            self.assertEqual(json.loads(row["steps_json"]), [])


if __name__ == "__main__":
    unittest.main()
