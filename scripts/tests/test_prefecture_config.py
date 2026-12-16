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
        self.assertTrue(config["prefectures"]["yamaguchi"]["publication_enabled"])
        self.assertEqual(get_default_prefecture()["name"], "山口県")

    def test_shimane_is_configured_but_collection_is_disabled(self):
        shimane = load_config()["prefectures"]["shimane"]
        self.assertEqual(shimane["code"], "32")
        self.assertFalse(shimane["enabled"])
        self.assertFalse(shimane["collection_enabled"])
        self.assertFalse(shimane["publication_enabled"])
        self.assertIn("松江市", shimane["municipalities"])
        self.assertIn("隠岐の島町", shimane["municipalities"])

    def test_shimane_has_official_source_inventory_but_all_sources_are_disabled(self):
        shimane = load_config()["prefectures"]["shimane"]
        sources = shimane["sources"]
        self.assertEqual(len(sources), 29)
        self.assertTrue(all(source["url"].startswith("https://") for source in sources))
        self.assertTrue(all(source["enabled"] is False for source in sources))
        self.assertEqual(sum(bool(source.get("audit_enabled")) for source in sources), 25)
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
        government_reference = next(
            source for source in sources
            if source["id"] == "shimane_large_retail_store_notifications"
        )
        self.assertEqual(government_reference["authority"], "government_first_party")
        self.assertEqual(government_reference["usage"], "manual_reference_only")
        self.assertFalse(government_reference["audit_enabled"])
        self.assertFalse(government_reference["enabled"])
        reference_sources = {source["id"]: source for source in sources if source["id"] in {"shimane_shoko_association_map", "oda_vacant_store_reference"}}
        self.assertEqual(len(reference_sources), 2)
        self.assertTrue(all(source["usage"] == "manual_reference_only" for source in reference_sources.values()))
        self.assertTrue(all(source["enabled"] is False for source in reference_sources.values()))
        self.assertEqual(reference_sources["oda_vacant_store_reference"]["default_municipality"], "大田市")
        yasugi = next(source for source in sources if source["id"] == "yasugi_city_news")
        self.assertEqual(yasugi["usage"], "candidate_discovery")
        self.assertFalse(yasugi["enabled"])
        self.assertTrue(yasugi["audit_enabled"])
        self.assertEqual(len(shimane["municipality_source_coverage"]), 19)
        self.assertTrue(all("shimane_shoko_association_map" in row["reference_source_ids"] for row in shimane["municipality_source_coverage"]))
        oda = next(row for row in shimane["municipality_source_coverage"] if row["municipality"] == "大田市")
        self.assertIn("oda_vacant_store_reference", oda["reference_source_ids"])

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

    def test_second_prefecture_can_be_enabled_when_collection_is_explicitly_enabled(self):
        config = load_config()
        config["prefectures"]["shimane"]["enabled"] = True
        config["prefectures"]["shimane"]["collection_enabled"] = True
        config["prefectures"]["shimane"]["public_path"] = "shimane"
        for source in config["prefectures"]["shimane"]["sources"]:
            source["enabled"] = source["usage"] == "candidate_discovery"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            loaded = load_config(path)
        self.assertTrue(loaded["prefectures"]["shimane"]["enabled"])

    def test_enabled_prefecture_requires_collection_enabled(self):
        config = load_config()
        config["prefectures"]["shimane"]["enabled"] = True
        config["prefectures"]["shimane"]["collection_enabled"] = False
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PrefectureConfigError):
                load_config(path)


    def test_all_19_municipalities_have_official_supporting_discovery_sources(self):
        shimane = load_config()["prefectures"]["shimane"]
        coverage = shimane["municipality_source_coverage"]
        self.assertEqual(len(coverage), 19)
        self.assertTrue(all(row.get("supporting_source_ids") for row in coverage))
        sources = {source["id"]: source for source in shimane["sources"]}
        for row in coverage:
            for source_id in row["supporting_source_ids"]:
                source = sources[source_id]
                self.assertEqual(source["usage"], "candidate_discovery")
                self.assertFalse(source["enabled"])
                self.assertTrue(source["audit_enabled"])
                self.assertEqual(source.get("default_municipality"), row["municipality"])
        self.assertEqual(sum(row["status"] == "gap" for row in coverage), 15)

if __name__ == "__main__":
    unittest.main()
