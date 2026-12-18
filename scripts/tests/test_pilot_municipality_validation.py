import json
import tempfile
import unittest
from pathlib import Path

from scripts.validate_pilot_municipality_master import validate


class PilotMunicipalityValidationTests(unittest.TestCase):
    def fixture(self):
        review_rows = []
        master_rows = []
        for code, name, legacy in [
            ("31201", "鳥取市", "312011"), ("32201", "松江市", "322016"),
            ("35203", "山口市", "352039")
        ]:
            pref_code = code[:2]
            pref_name = {"31": "鳥取県", "32": "島根県", "35": "山口県"}[pref_code]
            review_rows.append({"prefecture_code": pref_code, "prefecture_name": pref_name,
                                "municipality_code": code, "municipality_name": name,
                                "legacy_code": legacy})
            master_rows.append({"prefecture_code": pref_code, "name": name, "code": legacy})
        # The validator intentionally expects complete 19-municipality sets;
        # this compact fixture fills the remainder with unique synthetic records.
        for pref_code, pref_name, prefix, legacy_prefix in [
            ("31", "鳥取県", "31", "313"), ("32", "島根県", "32", "323"),
            ("35", "山口県", "35", "353")
        ]:
            existing = sum(1 for r in review_rows if r["prefecture_code"] == pref_code)
            for i in range(existing, 19):
                name = f"検証用{i}{pref_name}"
                n03 = f"{prefix}{i:03d}"
                legacy = f"{legacy_prefix}{i:03d}"
                review_rows.append({"prefecture_code": pref_code, "prefecture_name": pref_name,
                                    "municipality_code": n03, "municipality_name": name,
                                    "legacy_code": legacy})
                master_rows.append({"prefecture_code": pref_code, "name": name, "code": legacy})
        # The production validator checks that the source master is nationwide-sized.
        # Pad this isolated fixture to that shape without affecting any pilot lookup keys.
        while len(master_rows) < 1700:
            index = len(master_rows)
            pref_code = f"{(index % 47) + 1:02d}"
            master_rows.append({
                "prefecture_code": pref_code,
                "name": f"__fixture_extra_{index}",
                "code": f"{pref_code}{index:04d}",
            })
        return (
            {"schema_version": 2, "dataset_date": "2026-01-01",
             "publication_allowed": False, "production_master_replaced": False,
             "record_count": 57, "prefecture_count": 3, "records": review_rows},
            {"prefecture_count": 47, "records": master_rows},
        )

    def test_valid_review_matches_master_without_enabling_publication(self):
        review, master = self.fixture()
        result = validate(review, master)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["matched_production_records"], 57)
        self.assertFalse(result["publication_allowed"])
        self.assertFalse(result["production_master_modified"])

    def test_mismatched_legacy_code_is_reported(self):
        review, master = self.fixture()
        review["records"][0]["legacy_code"] = "999999"
        result = validate(review, master)
        self.assertEqual(result["status"], "failed")
        self.assertTrue(any("legacy code mismatch" in error for error in result["errors"]))

    def test_publication_cannot_be_enabled_in_review_data(self):
        review, master = self.fixture()
        review["publication_allowed"] = True
        result = validate(review, master)
        self.assertEqual(result["status"], "failed")


if __name__ == "__main__":
    unittest.main()
