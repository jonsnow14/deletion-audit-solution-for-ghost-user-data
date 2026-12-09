"""Milestone 1 exit checks: vocabulary coverage, profile record, warehouse load."""

from __future__ import annotations

import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path

from src.dictionary import CANONICAL_SYSTEM_IDS, EVIDENCE_ORIGINS_BY_NAME, owning_system
from src.ingest import (
    DEFAULT_DATASET,
    DEFAULT_PROFILE,
    REPO_ROOT,
    declared_systems,
    display_path,
    main,
    prepare,
    write_outputs,
)


class Milestone1Test(unittest.TestCase):
    def test_sample_ids_and_non_deletion_cases_are_defined(self) -> None:
        profile, _text = prepare(DEFAULT_DATASET)
        systems = [name for name, _count in profile["sample_systems"]]  # type: ignore[union-attr]
        prefixes = [name for name, _count in profile["sample_prefixes"]]  # type: ignore[union-attr]
        self.assertEqual(
            systems,
            [
                "account_service",
                "search_service",
                "support_platform",
                "analytics_platform",
                "security_service",
                "integration_service",
                "backup_service",
                "export_service",
                "identity_service",
            ],
        )
        self.assertEqual(
            prefixes,
            [
                "account",
                "search",
                "support",
                "analytics",
                "audit_record",
                "data_flow",
                "backup",
                "export",
                "tombstone",
            ],
        )
        self.assertEqual(
            [case[0] for case in profile["non_deletion_cases"]],  # type: ignore[union-attr]
            [
                "case_533",
                "case_534",
                "case_535",
                "case_536",
                "case_537",
                "case_538",
                "case_539",
                "case_540",
                "case_541",
                "case_542",
            ],
        )

    def test_owning_system_uses_the_prefix_vocabulary(self) -> None:
        self.assertEqual(owning_system("audit_record_7206"), "security_service")
        self.assertEqual(owning_system("email_delivery_354"), "email_delivery_service")
        self.assertIsNone(owning_system("object_19"))

    def test_committed_profile_matches_a_fresh_read(self) -> None:
        _profile, text = prepare(DEFAULT_DATASET)
        self.assertEqual(DEFAULT_PROFILE.read_text(encoding="utf-8"), text)

    def test_warehouse_loads_nine_csvs_and_the_manifest(self) -> None:
        _profile, _text = prepare(DEFAULT_DATASET)
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "warehouse.sqlite"
            profile_path = Path(tmp) / "warehouse_profile.md"
            profile = write_outputs(DEFAULT_DATASET, db_path, profile_path)
            self.assertEqual(profile["row_counts"], {  # type: ignore[index]
                "deletion_requests": 518,
                "sample_deletion_requests": 32,
                "sample_output": 32,
                "user_identities": 850,
                "user_audit_log": 306,
                "system_activity": 4011,
                "deletion_rules": 15,
                "evidence_files": 94,
                "output_template": 0,
            })
            conn = sqlite3.connect(db_path)
            try:
                names = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                self.assertTrue(
                    {
                        "deletion_requests",
                        "sample_deletion_requests",
                        "sample_output",
                        "user_identities",
                        "user_audit_log",
                        "system_activity",
                        "deletion_rules",
                        "evidence_files",
                        "output_template",
                        "evidence_manifest",
                    }.issubset(names)
                )
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM evidence_manifest").fetchone()[0],
                    94,
                )
                self.assertEqual(
                    conn.execute(
                        """
                        SELECT related_system_id FROM evidence_manifest
                        WHERE file_id = 'evidence_54'
                        """
                    ).fetchone()[0],
                    "account_service",
                )
            finally:
                conn.close()

    def test_pinned_origin_files_do_not_declare_other_systems(self) -> None:
        mismatches = []
        for row in _evidence_rows():
            origin = EVIDENCE_ORIGINS_BY_NAME[row["origin"]]
            if not origin.system_id:
                continue
            path = DEFAULT_DATASET / row["file_path"]
            extra = declared_systems(path) - {origin.system_id}
            if extra:
                mismatches.append(
                    f"{row['file_id']} pinned to {origin.system_id} declares {sorted(extra)}"
                )
        self.assertEqual(mismatches, [])

    def test_handover_declares_multiple_systems(self) -> None:
        path = DEFAULT_DATASET / "evidence/records/customer_account_handover_20261001.txt"
        systems = declared_systems(path)
        self.assertGreaterEqual(len(systems), 2)
        self.assertTrue(systems <= CANONICAL_SYSTEM_IDS)
        origin = EVIDENCE_ORIGINS_BY_NAME["customer_account_service"]
        self.assertIsNone(origin.system_id)

    def test_display_path_survives_relative_and_external_paths(self) -> None:
        self.assertEqual(
            display_path(REPO_ROOT / "data" / "warehouse.sqlite"),
            "data/warehouse.sqlite",
        )
        self.assertEqual(
            display_path(Path("data/warehouse.sqlite")),
            "data/warehouse.sqlite",
        )
        outside = Path(tempfile.gettempdir()) / "warehouse.sqlite"
        self.assertEqual(display_path(outside), str(outside.resolve()))

    def test_main_external_output_paths_exit_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            code = main(
                [
                    "--dataset",
                    str(DEFAULT_DATASET),
                    "--db",
                    str(tmp_path / "warehouse.sqlite"),
                    "--profile",
                    str(tmp_path / "warehouse_profile.md"),
                ]
            )
            self.assertEqual(code, 0)
            self.assertTrue((tmp_path / "warehouse.sqlite").is_file())
            self.assertTrue((tmp_path / "warehouse_profile.md").is_file())


def _evidence_rows() -> list[dict[str, str]]:
    with (DEFAULT_DATASET / "evidence_files.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


if __name__ == "__main__":
    unittest.main()
