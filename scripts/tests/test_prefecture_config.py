import json
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from prefecture_config import (
    PrefectureConfigError,
    get_default_prefecture,
    load_config,
)


class PrefectureConfigTests(unittest.TestCase):
    def test_yamaguchi_remains_the_only_enabled_prefecture(self):
        config = load_config()
        self.assertEqual(config["default_prefecture"], "yamaguchi")
        self.assertTrue(config["prefectures"]["yamaguchi"]["enabled"])
        self.assertTrue(config["prefectures"]["yamaguchi"]["collection_enabled"])
        self.assertEqual(get_default_prefecture()["name"], "山口県")

    def test_shimane_is_configured_but_collection_is_disabled(self):
        shimane = load_config()["prefectures"]["shimane"]
        self.assertEqual(shimane["code"], "32")
        self.assertFalse(shimane["enabled"])
        self.assertFalse(shimane["collection_enabled"])
        self.assertIn("松江市", shimane["municipalities"])
        self.assertIn("隠岐の島町", shimane["municipalities"])

    def test_shimane_has_official_source_inventory_but_all_sources_are_disabled(self):
        shimane = load_config()["prefectures"]["shimane"]
        sources = shimane["sources"]
        self.assertEqual(len(sources), 9)
        self.assertTrue(all(source["url"].startswith("https://") for source in sources))
        self.assertTrue(all(source["enabled"] is False for source in sources))
        for source_id, municipality in (
            ("izumi_yumetown_izumo_shop_news", "出雲市"),
            ("izumi_yumetown_hamada_shop_news", "浜田市"),
            ("izumi_yumetown_masuda_shop_news", "益田市"),
        ):
            source = next(item for item in sources if item["id"] == source_id)
            self.assertEqual(source["default_municipality"], municipality)
            self.assertEqual(source["domain"], "www.izumi.jp")
            self.assertEqual(source["usage"], "candidate_discovery")
            self.assertTrue(source["audit_enabled"])
        self.assertEqual(
            next(source for source in sources if source["id"] == "youme_town_izumo_shop_directory")["usage"],
            "manual_reference_only",
        )
        juntendo_news = next(source for source in sources if source["id"] == "juntendo_official_news")
        self.assertEqual(juntendo_news["usage"], "candidate_discovery")
        self.assertFalse(juntendo_news["enabled"])
        juntendo_directory = next(
            source for source in sources
            if source["id"] == "juntendo_official_new_store_directory"
        )
        self.assertEqual(juntendo_directory["usage"], "manual_reference_only")
        self.assertFalse(juntendo_directory["enabled"])

    def test_source_cannot_be_enabled_while_prefecture_collection_is_disabled(self):
        config = load_config()
        config["prefectures"]["shimane"]["sources"][0]["enabled"] = True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PrefectureConfigError):
                load_config(path)

    def test_unknown_default_prefecture_is_rejected(self):
        config = load_config()
        config["default_prefecture"] = "tottori"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PrefectureConfigError):
                load_config(path)

    def test_disabled_prefecture_cannot_collect(self):
        config = load_config()
        config["prefectures"]["shimane"]["collection_enabled"] = True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PrefectureConfigError):
                load_config(path)

    def test_second_enabled_prefecture_is_rejected_until_rollout(self):
        config = load_config()
        config["prefectures"]["shimane"]["enabled"] = True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PrefectureConfigError):
                load_config(path)


if __name__ == "__main__":
    unittest.main()
