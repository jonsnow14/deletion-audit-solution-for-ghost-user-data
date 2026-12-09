"""Milestone 3 exit checks: identity graph and sample resource linking."""

from __future__ import annotations

import unittest
from pathlib import Path

from src.identity import load_identity_graph, padded_account_id
from src.ingest import DEFAULT_DATASET
from src.link import (
    DEFAULT_REPORT,
    UNEVIDENCED_AUDIT_RECORDS,
    CaseLinks,
    compare_sample,
    link_cases,
    load_expected_resources,
    main,
    _padded_accounts,
)


class Milestone3Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = load_identity_graph(DEFAULT_DATASET)
        cls.linked = {item.case_id: item for item in link_cases(DEFAULT_DATASET, sample_only=True)}
        cls.expected = load_expected_resources(DEFAULT_DATASET)

    def test_historical_emails_and_hashes_resolve(self) -> None:
        self.assertEqual(
            self.graph.resolve_request_email("nadia.ionescu@yahoo.com"),
            ["user_10"],
        )
        self.assertEqual(
            self.graph.resolve_request_email("noah.f438085@outlook.com"),
            ["user_29"],
        )
        self.assertEqual(
            self.graph.resolve_request_email("camille.bernard86@outlook.com"),
            ["user_30"],
        )
        self.assertEqual(
            self.graph.resolve_request_email("camille.bernard@outlook.com"),
            ["user_30"],
        )
        person = self.graph.person("user_12")
        self.assertIsNotNone(person)
        self.assertTrue(any(digest.startswith("44a65154") for digest in person.hashes))

    def test_padded_account_is_last_resort(self) -> None:
        self.assertEqual(padded_account_id("user_04"), "account_004")
        self.assertIn("account_004", self.linked["case_04"].resource_ids)
        self.assertEqual(self.linked["case_04"].resources["account_004"].methods, {"padded"})
        self.assertNotIn("account_032", self.linked["case_11"].resource_ids)
        self.assertIn("account_4248", self.linked["case_11"].resource_ids)
        self.assertNotIn("account_012", self.linked["case_12"].resource_ids)
        self.assertIn("account_9797", self.linked["case_12"].resource_ids)

    def test_padded_does_not_steal_another_persons_account(self) -> None:
        owner = CaseLinks(
            case_id="case_23",
            user_id="user_23",
            request_email="owner@example.com",
            reported_at="2026-09-05T12:00:00Z",
            audit_at="2026-09-15T12:00:00Z",
            reported_status="NOT_STARTED",
        )
        owner.attach("account_410", "worker", system_id="account_service")
        claimant = CaseLinks(
            case_id="case_412",
            user_id="user_410",
            request_email="claimant@example.com",
            reported_at="2026-03-28T12:00:00Z",
            audit_at="2026-03-30T12:00:00Z",
            reported_status="COMPLETE",
        )
        free = CaseLinks(
            case_id="case_04",
            user_id="user_04",
            request_email="free@example.com",
            reported_at="2026-01-01T00:00:00Z",
            audit_at="2026-01-02T00:00:00Z",
            reported_status="COMPLETE",
        )
        cases = {
            "case_412": claimant,
            "case_23": owner,
            "case_04": free,
        }
        owners = {"account_410": {"user_23"}}
        _padded_accounts(cases, owners)
        self.assertNotIn("account_410", claimant.resource_ids)
        self.assertIn("account_410", owner.resource_ids)
        self.assertIn("account_004", free.resource_ids)
        self.assertEqual(free.resources["account_004"].methods, {"padded"})
        self.assertIn("user_04", owners["account_004"])

    def test_trace_subject_joins_flow_and_backup(self) -> None:
        self.assertIn("data_flow_9846", self.linked["case_15"].resource_ids)
        self.assertIn("explicit", self.linked["case_15"].resources["data_flow_9846"].methods)
        self.assertIn("backup_3245", self.linked["case_17"].resource_ids)
        self.assertIn("audit_record_1596", self.linked["case_15"].resource_ids)
        self.assertIn("audit_record_4902", self.linked["case_09"].resource_ids)

    def test_sample_linked_set_covers_answer_resources(self) -> None:
        diff = compare_sample(list(self.linked.values()), self.expected)
        missing_account: list[str] = []
        missing_audit: list[str] = []
        missing_other: list[str] = []
        extra_step: list[str] = []
        for case_id, item in sorted(diff.items()):
            for rid in item["missing"]:
                line = f"{case_id}:{rid}"
                if rid.startswith("account_"):
                    missing_account.append(line)
                elif rid.startswith("audit_record_"):
                    if rid not in UNEVIDENCED_AUDIT_RECORDS:
                        missing_audit.append(line)
                else:
                    missing_other.append(line)
            for rid in item["extra"]:
                rec = self.linked[case_id].resources[rid]
                if rec.system_id:
                    extra_step.append(f"{case_id}:{rid}:{','.join(sorted(rec.methods))}")
        self.assertEqual(missing_account, [])
        self.assertEqual(missing_audit, [])
        self.assertEqual(missing_other, [])
        self.assertEqual(extra_step, [])

    def test_committed_report_matches_a_fresh_run(self) -> None:
        code = main(["--check"])
        self.assertEqual(code, 0)
        self.assertTrue(DEFAULT_REPORT.is_file())


if __name__ == "__main__":
    unittest.main()
