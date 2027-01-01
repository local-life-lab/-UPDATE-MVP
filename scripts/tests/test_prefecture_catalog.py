import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOG = json.loads((ROOT / "data" / "prefecture_catalog.json").read_text(encoding="utf-8"))


class PrefectureCatalogTests(unittest.TestCase):
    def test_catalog_contains_all_47_prefectures(self):
        prefectures = CATALOG["prefectures"]
        self.assertEqual(len(prefectures), 47)
        self.assertEqual(len({item["id"] for item in prefectures}), 47)
        self.assertEqual(len({item["code"] for item in prefectures}), 47)

    def test_all_prefectures_are_active(self):
        # 2027-01-01 decision: every prefecture is publication-enabled.
        active = [item["id"] for item in CATALOG["prefectures"] if item["enabled"]]
        self.assertEqual(len(active), 47)
        shimane = next(item for item in CATALOG["prefectures"] if item["id"] == "shimane")
        self.assertEqual(shimane["status"], "active")
        self.assertTrue(shimane["enabled"])

    def test_every_prefecture_has_a_public_data_path(self):
        for item in CATALOG["prefectures"]:
            self.assertEqual(item["status"], "active")
            self.assertTrue(item["enabled"])
            expected = (
                "data/published.json" if item["id"] == "yamaguchi"
                else f"data/regions/{item['id']}/published.json"
            )
            self.assertEqual(item["public_data_path"], expected)


if __name__ == "__main__":
    unittest.main()
