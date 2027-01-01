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
    def test_yamaguchi_remains_default_and_all_prefectures_publication_enabled(self):
        config = load_config()
        self.assertEqual(config["default_prefecture"], "yamaguchi")
        self.assertTrue(config["prefectures"]["yamaguchi"]["enabled"])
        self.assertTrue(config["prefectures"]["yamaguchi"]["collection_enabled"])
        self.assertTrue(config["prefectures"]["yamaguchi"]["publication_enabled"])
        self.assertEqual(get_default_prefecture()["name"], "山口県")
        # 2027-01-01 decision: all 47 prefectures are publication-enabled.
        self.assertEqual(len(config["prefectures"]), 47)
        for prefecture in config["prefectures"].values():
            self.assertTrue(prefecture["enabled"])
            self.assertTrue(prefecture["collection_enabled"])
            self.assertTrue(prefecture["publication_enabled"])
            self.assertFalse(prefecture["review_only_mode"])

    def test_shimane_is_configured_for_publication(self):
        shimane = load_config()["prefectures"]["shimane"]
        self.assertEqual(shimane["code"], "32")
        self.assertTrue(shimane["enabled"])
        self.assertTrue(shimane["collection_enabled"])
        self.assertFalse(shimane["review_only_mode"])
        # Legacy auto-opening stays off outside Yamaguchi; national
        # auto-publication goes through the six-item official gate.
        self.assertFalse(shimane["auto_opening"]["enabled"])
        self.assertTrue(shimane["publication_enabled"])
        self.assertIn("松江市", shimane["municipalities"])
        self.assertIn("隠岐の島町", shimane["municipalities"])

    def test_shimane_source_inventory_is_complete_and_fail_closed(self):
        shimane = load_config()["prefectures"]["shimane"]
        sources = shimane["sources"]
        source_by_id = {source["id"]: source for source in sources}

        self.assertGreaterEqual(len(sources), 29)
        self.assertEqual(len(source_by_id), len(sources), "source IDs must be unique")
        self.assertTrue(all(source.get("url", "").startswith("https://") for source in sources))
        self.assertTrue(all(source.get("enabled") is False for source in sources))
        self.assertGreaterEqual(sum(bool(source.get("audit_enabled")) for source in sources), 25)

        required_fields = {"id", "name", "url", "domain", "type", "authority", "usage", "enabled", "audit_enabled"}
        for source in sources:
            self.assertTrue(required_fields.issubset(source), f"incomplete source: {source.get('id')}")
            self.assertTrue(source["id"])
            self.assertTrue(source["domain"])
            self.assertIn(source["usage"], {
                "candidate_discovery", "manual_reference_only", "publication_evidence"
            })

        for source_id, municipality in (
            ("izumi_yumetown_izumo_shop_news", "出雲市"),
            ("izumi_yumetown_hamada_shop_news", "浜田市"),
            ("izumi_yumetown_masuda_shop_news", "益田市"),
            ("aeon_matsue_official_updates", "松江市"),
            ("aeon_izumo_official_updates", "出雲市"),
            ("kirara_group_official_news", "出雲市"),
            ("araessa_official_news", "安来市"),
            ("ja_shimane_unnan_news", "雲南市"),
        ):
            self.assertIn(source_id, source_by_id)
            source = source_by_id[source_id]
            self.assertEqual(source["default_municipality"], municipality)
            self.assertFalse(source["enabled"])
            self.assertTrue(source["audit_enabled"])
            row = next(item for item in shimane["municipality_source_coverage"]
                       if item["municipality"] == municipality)
            self.assertIn(source_id, row["source_ids"])

        self.assertIn("loft_national_store_opening_news", source_by_id)
        loft = source_by_id["loft_national_store_opening_news"]
        self.assertFalse(loft["enabled"])
        self.assertTrue(loft["audit_enabled"])
        self.assertEqual(loft["location_aliases"]["出雲ロフト"], "出雲市")

        directory = source_by_id["shimane_michinoeki_official_directory"]
        self.assertEqual(directory["usage"], "manual_reference_only")
        self.assertFalse(directory["enabled"])
        self.assertFalse(directory["audit_enabled"])

        self.assertEqual(len(shimane["municipality_source_coverage"]), 19)
        for row in shimane["municipality_source_coverage"]:
            for source_id in row.get("source_ids", []):
                self.assertIn(source_id, source_by_id, f"unknown source mapped to {row['municipality']}: {source_id}")
            for source_id in row.get("reference_source_ids", []):
                self.assertIn(source_id, source_by_id, f"unknown reference mapped to {row['municipality']}: {source_id}")

        government_reference = source_by_id["shimane_large_retail_store_notifications"]
        self.assertEqual(government_reference["authority"], "government_first_party")
        self.assertEqual(government_reference["usage"], "manual_reference_only")
        self.assertFalse(government_reference["audit_enabled"])
        self.assertFalse(government_reference["enabled"])

        reference_ids = {"shimane_shoko_association_map", "oda_vacant_store_reference", "shimane_michinoeki_official_directory"}
        reference_sources = {source_id: source_by_id[source_id] for source_id in reference_ids}
        self.assertTrue(all(source["usage"] == "manual_reference_only" for source in reference_sources.values()))
        self.assertTrue(all(source["enabled"] is False for source in reference_sources.values()))
        self.assertEqual(reference_sources["oda_vacant_store_reference"]["default_municipality"], "大田市")

        self.assertTrue(shimane["collection_enabled"])
        self.assertTrue(shimane["publication_enabled"])

    def test_secondary_regional_news_sources_are_audit_only_and_require_primary_confirmation(self):
        shimane = load_config()["prefectures"]["shimane"]
        sources = {source["id"]: source for source in shimane["sources"]}
        expected = {
            "goguynet_shimane_regional_open_close": "goguynet.jp",
            "goguynet_matsue_yasugi_open_close": "matsue-yasugi.goguynet.jp",
            "bss_shimane_news_archive": "newsdig.tbs.co.jp",
        }
        for source_id, domain in expected.items():
            self.assertIn(source_id, sources)
            source = sources[source_id]
            self.assertEqual(source["domain"], domain)
            self.assertEqual(source["authority"], "regional_media_secondary")
            self.assertEqual(source["usage"], "candidate_discovery")
            self.assertFalse(source["enabled"])
            self.assertTrue(source["audit_enabled"])
            self.assertTrue(source["verification_required"])
            self.assertIn("一次情報", source["scope_rule"])
        self.assertTrue(shimane["collection_enabled"])
        self.assertTrue(shimane["publication_enabled"])

    def test_shimane_municipality_source_ids_resolve_and_sources_remain_disabled(self):
        shimane = load_config()["prefectures"]["shimane"]
        sources = {source["id"]: source for source in shimane["sources"]}
        for municipality in shimane["municipality_source_coverage"]:
            for source_id in municipality.get("source_ids", []) + municipality.get("reference_source_ids", []) + municipality.get("supporting_source_ids", []):
                self.assertIn(source_id, sources, f"{municipality['municipality']}: unknown source {source_id}")
        for source in shimane["sources"]:
            self.assertFalse(source.get("enabled", False), source["id"])
        self.assertTrue(shimane["collection_enabled"])
        self.assertTrue(shimane["publication_enabled"])
        self.assertEqual(len(shimane["municipality_source_coverage"]), 19)

    def test_shimane_operator_and_chamber_sources_are_review_only(self):
        shimane = load_config()["prefectures"]["shimane"]
        sources = {source["id"]: source for source in shimane["sources"]}
        expected = {
            "matsuya_foods_shimane_store_news": ("www.matsuyafoods.co.jp", "operator_first_party"),
            "misato_shokokai_news": ("misato.shoko-shimane.or.jp", "business_association_secondary"),
            "ohnan_shokokai_news": ("oonan.shoko-shimane.or.jp", "business_association_secondary"),
            "tsuwano_shokokai_news": ("tsuwano.shoko-shimane.or.jp", "business_association_secondary"),
        }
        for source_id, (domain, authority) in expected.items():
            source = sources[source_id]
            self.assertEqual(source["domain"], domain)
            self.assertEqual(source["authority"], authority)
            self.assertFalse(source["enabled"])
            self.assertTrue(source["audit_enabled"])
        self.assertTrue(shimane["collection_enabled"])
        self.assertTrue(shimane["publication_enabled"])

    def test_shimane_hero_image_uses_valid_wikimedia_hash_path(self):
        import json
        from pathlib import Path
        catalog = json.loads(Path("data/prefecture_catalog.json").read_text(encoding="utf-8"))
        shimane = next(item for item in catalog["prefectures"] if item["id"] == "shimane")
        self.assertEqual(len(shimane["hero_images"]), 1)
        self.assertEqual(shimane["hero_images"][0]["url"], "https://commons.wikimedia.org/wiki/Special:FilePath/Lake-Shinji_Yomegashima_sunset.jpg?width=1400")

    def test_source_cannot_be_enabled_while_prefecture_collection_is_disabled(self):
        config = load_config()
        config["prefectures"]["shimane"]["collection_enabled"] = False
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
        config["prefectures"]["shimane"]["enabled"] = False
        config["prefectures"]["shimane"]["collection_enabled"] = True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PrefectureConfigError):
                load_config(path)

    def test_shimane_and_tottori_are_publication_enabled_with_sources_still_gated(self):
        config = load_config()
        for prefecture_id in ("shimane", "tottori"):
            prefecture = config["prefectures"][prefecture_id]
            self.assertTrue(prefecture["enabled"])
            self.assertTrue(prefecture["collection_enabled"])
            self.assertFalse(prefecture["review_only_mode"])
            self.assertTrue(prefecture["publication_enabled"])
            self.assertFalse(prefecture["auto_opening"]["enabled"])
            self.assertTrue(all(not source.get("enabled", False) for source in prefecture.get("sources", [])))
        tottori = config["prefectures"]["tottori"]
        self.assertEqual(tottori["code"], "31")
        self.assertEqual(len(tottori["municipalities"]), 19)
        self.assertTrue(any(s["authority"] == "operator_first_party" for s in tottori["sources"]))
        self.assertTrue(any(s["authority"] == "regional_media_secondary" and s["verification_required"] for s in tottori["sources"]))
        self.assertGreaterEqual(sum(s["authority"] in {"government_first_party", "municipal_government_first_party"} for s in tottori["sources"]), 5)
        self.assertTrue(all(s["review_only_enabled"] and not s["enabled"] for s in tottori["sources"]))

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


    def test_review_only_mode_rejects_any_publication_or_live_source_flag(self):
        config = load_config()
        config["prefectures"]["shimane"]["review_only_mode"] = True
        config["prefectures"]["shimane"]["publication_enabled"] = True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PrefectureConfigError):
                load_config(path)

        config = load_config()
        config["prefectures"]["tottori"]["review_only_mode"] = True
        config["prefectures"]["tottori"]["publication_enabled"] = False
        config["prefectures"]["tottori"]["sources"][0]["enabled"] = True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PrefectureConfigError):
                load_config(path)

if __name__ == "__main__":
    unittest.main()
