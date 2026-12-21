import json
import tempfile
import unittest
from pathlib import Path

from scripts.national_candidate_router import (
    classify_location, load_prefecture_index, route_candidates, build_outputs
)


class NationalCandidateRouterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.by_id, cls.by_name, cls.municipalities = load_prefecture_index()

    def test_explicit_other_prefecture_in_title_routes_away_from_source_region(self):
        item = {
            "title": "【鳥取県鳥取市】新しい店舗がオープン",
            "url": "https://example.jp/tottori-shop",
            "area": ["山口県内"],
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "tottori")
        self.assertEqual(confidence, "high")

    def test_labeled_store_address_in_body_routes_to_shimane(self):
        item = {
            "title": "新店舗オープンのお知らせ",
            "url": "https://example.jp/shimane-shop",
            "body_excerpt": "店舗所在地：島根県松江市殿町です。",
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "shimane")
        self.assertEqual(confidence, "high")

    def test_prefecture_and_municipality_in_title_routes_with_high_confidence(self):
        item = {
            "title": "【島根県松江市】新しいカフェがオープン",
            "url": "https://example.jp/matsue-cafe",
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "shimane")
        self.assertEqual(confidence, "high")

    def test_city_only_store_context_routes_using_validated_extraction(self):
        item = {
            "title": "新店舗オープンのお知らせ",
            "url": "https://example.jp/matsue-city-only",
            "article_body_excerpt": "新店舗「青空カフェ」を松江市にオープンします。",
        }
        routed, unclassified = route_candidates(
            [item], self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(unclassified, [])
        self.assertEqual(len(routed["shimane"]), 1)
        self.assertEqual(routed["shimane"][0]["routing_confidence"], "medium")
        self.assertFalse(routed["shimane"][0]["publication_allowed"])

    def test_invalid_extracted_prefecture_municipality_pair_is_rejected(self):
        item = {
            "title": "新店舗オープンのお知らせ",
            "url": "https://example.jp/invalid-extraction",
            "location_extraction": {
                "prefecture_id": "tottori",
                "matched_municipality": "松江市",
                "location_type": "contextual_municipality",
                "address": "新店舗を松江市にオープン",
            },
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "")
        self.assertEqual(confidence, "unclassified")

    def test_municipality_only_title_is_held_for_review(self):
        item = {
            "title": "【松江市】新しいカフェがオープン",
            "url": "https://example.jp/matsue-cafe-uncertain",
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "")
        self.assertEqual(confidence, "unclassified")

    def test_head_office_mention_in_body_is_not_store_address(self):
        item = {
            "title": "新店舗オープンのお知らせ",
            "url": "https://example.jp/head-office",
            "body_excerpt": "運営会社の本社所在地は島根県松江市殿町です。店舗は県外です。",
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "")
        self.assertEqual(confidence, "unclassified")

    def test_structured_store_address_routes_to_tottori(self):
        item = {
            "title": "新店舗オープンのお知らせ",
            "url": "https://example.jp/tottori-address",
            "store_address": "鳥取県鳥取市今町2丁目",
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "tottori")
        self.assertEqual(confidence, "high")

    def test_regional_source_area_routes_prefecture_only_when_no_location(self):
        item = {
            "title": "新しい店舗がオープン",
            "url": "https://example.jp/regional-feed",
            "area": ["島根県内"],
            "source_name": "島根地域ニュース",
        }
        prefecture_id, confidence, reason = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "shimane")
        self.assertEqual(confidence, "low")
        self.assertIn("情報源の対象地域", reason)

    def test_national_source_area_does_not_route(self):
        item = {
            "title": "新しい店舗がオープン",
            "url": "https://example.jp/national-feed",
            "area": ["全国"],
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "")
        self.assertEqual(confidence, "unclassified")

    def test_regional_source_does_not_override_explicit_other_prefecture(self):
        item = {
            "title": "【鳥取県鳥取市】新しい店舗がオープン",
            "url": "https://example.jp/regional-conflict",
            "area": ["島根県内"],
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "tottori")
        self.assertEqual(confidence, "high")

    def test_feed_area_is_never_used_as_store_location(self):
        item = {
            "title": "新しい店舗がオープン",
            "url": "https://example.jp/unknown",
            "area": ["山口県内"],
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "")
        self.assertEqual(confidence, "unclassified")

    def test_multiple_prefectures_in_headline_are_held(self):
        item = {
            "title": "島根県と鳥取県で新店舗がオープン",
            "url": "https://example.jp/conflict",
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "")
        self.assertEqual(confidence, "unclassified")

    def test_duplicate_url_is_merged_and_all_records_are_review_only(self):
        rows = [
            {"title": "【鳥取県鳥取市】新店舗オープン", "url": "https://example.jp/a?utm_source=x"},
            {"title": "【鳥取県鳥取市】新店舗オープン", "url": "https://example.jp/a"},
        ]
        routed, unclassified = route_candidates(
            rows, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(unclassified, [])
        self.assertEqual(len(routed["tottori"]), 1)
        self.assertEqual(routed["tottori"][0]["duplicate_count"], 2)
        self.assertFalse(routed["tottori"][0]["publication_allowed"])
        self.assertEqual(routed["tottori"][0]["review_status"], "未確認・公開禁止")

    def test_conflicting_duplicate_locations_are_unclassified(self):
        rows = [
            {"title": "【鳥取県鳥取市】新店舗オープン", "url": "https://example.jp/shared"},
            {"title": "【島根県松江市】新店舗オープン", "url": "https://example.jp/shared"},
        ]
        routed, unclassified = route_candidates(
            rows, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(sum(len(items) for items in routed.values()), 0)
        self.assertEqual(len(unclassified), 1)
        self.assertIn("競合", unclassified[0]["routing_reason"])

    def test_build_outputs_creates_review_only_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            catalog = root / "catalog.json"
            config = root / "config.json"
            inputs = root / "input.json"
            catalog.write_text(json.dumps({
                "prefectures": [{"id": "tottori", "name": "鳥取県", "code": "31"}]
            }, ensure_ascii=False), encoding="utf-8")
            config.write_text(json.dumps({"prefectures": {"tottori": {"municipalities": ["鳥取市"]}}}, ensure_ascii=False), encoding="utf-8")
            inputs.write_text(json.dumps({"candidates": [{
                "title": "【鳥取県鳥取市】新店舗オープン",
                "url": "https://example.jp/tottori"
            }, {
                "title": "新店舗オープンのお知らせ",
                "url": "https://example.jp/unknown"
            }]}, ensure_ascii=False), encoding="utf-8")
            output = root / "national_inbox"
            summary = build_outputs([inputs], output, catalog, config, root / "missing-master.json")
            self.assertEqual(summary["routed_candidate_count"], 1)
            self.assertEqual(summary["unclassified_candidate_count"], 1)
            self.assertEqual(sum(summary["unclassified_reason_counts"].values()), 1)
            self.assertFalse(summary["publication_enabled"])
            payload = json.loads((output / "tottori.json").read_text(encoding="utf-8"))
            self.assertFalse(payload["publication_allowed"])
            self.assertTrue((root / "national_routing_report.json").exists())



    def test_prefecture_qualified_city_store_title_routes_medium(self):
        item = {
            "title": "群馬県初出店！クレーン横丁 極 高崎店がオープン",
            "url": "https://example.jp/takasaki",
        }
        prefecture_id, confidence, reason = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "gunma")
        self.assertEqual(confidence, "medium")
        self.assertIn("高崎市", reason)

    def test_unclassified_diagnostics_distinguish_google_wrapper(self):
        from scripts.national_candidate_router import classify_unclassified_diagnostic
        item = {
            "title": "新店舗オープン",
            "article_body_excerpt": "Google ニュースが世界中のニュース提供元から集約した広範囲にわたる最新情報",
            "body_excerpt_method": "RSS description",
            "article_fetch_status": "excerpt_found",
        }
        self.assertEqual(
            classify_unclassified_diagnostic(item, self.by_id, self.municipalities),
            "google_news_wrapper_text_only",
        )

    def test_unclassified_diagnostics_distinguish_request_cap(self):
        from scripts.national_candidate_router import classify_unclassified_diagnostic
        item = {"title": "新店舗オープン", "body_excerpt_method": "not_fetched_limit"}
        self.assertEqual(
            classify_unclassified_diagnostic(item, self.by_id, self.municipalities),
            "article_page_not_fetched_request_cap",
        )

    def test_official_master_covers_all_prefectures_and_designated_wards(self):
        from scripts.national_candidate_router import DEFAULT_MASTER, load_json
        master = load_json(DEFAULT_MASTER, {})
        self.assertEqual(master["prefecture_count"], 47)
        self.assertGreaterEqual(master["record_count"], 1900)
        self.assertTrue(any(row["type"] == "designated_city_ward" for row in master["records"]))

    def test_exact_master_match_routes_osaka_ward_address(self):
        item = {
            "title": "【大阪府大阪市北区】新店舗オープン",
            "url": "https://example.jp/osaka-ward",
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "osaka")
        self.assertEqual(confidence, "high")

    def test_prefecture_plus_unknown_city_suffix_is_not_enough(self):
        item = {
            "title": "【鳥取県架空市】新店舗オープン",
            "url": "https://example.jp/fake-municipality",
        }
        prefecture_id, confidence, _ = classify_location(
            item, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(prefecture_id, "")
        self.assertEqual(confidence, "unclassified")


if __name__ == "__main__":
    unittest.main()
