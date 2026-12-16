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

    def test_only_yamaguchi_is_active_and_shimane_is_preparing(self):
        active = [item["id"] for item in CATALOG["prefectures"] if item["enabled"]]
        self.assertEqual(active, ["yamaguchi"])
        shimane = next(item for item in CATALOG["prefectures"] if item["id"] == "shimane")
        self.assertEqual(shimane["status"], "preparing")
        self.assertFalse(shimane["enabled"])

    def test_all_other_prefectures_are_not_configured(self):
        for item in CATALOG["prefectures"]:
            if item["id"] not in {"yamaguchi", "shimane"}:
                self.assertEqual(item["status"], "not_configured")
                self.assertFalse(item["enabled"])


if __name__ == "__main__":
    unittest.main()
