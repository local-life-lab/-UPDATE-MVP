import unittest

from scripts.national_location_enrichment import (
    enrich_candidate,
    extract_labeled_store_location,
    extract_contextual_store_location,
)
from scripts.national_candidate_router import load_prefecture_index


class NationalLocationEnrichmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.by_id, cls.by_name, cls.municipalities = load_prefecture_index()

    def test_extracts_explicit_store_address_label(self):
        result = extract_labeled_store_location(
            "新店舗「テスト店」。店舗所在地：島根県松江市殿町1番地。2027年開店予定。",
            self.by_id, self.municipalities,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["prefecture_id"], "shimane")
        self.assertIn("島根県松江市", result["address"])

    def test_does_not_treat_company_head_office_as_store_address(self):
        result = extract_labeled_store_location(
            "運営会社の本社所在地は島根県松江市殿町です。新店舗は県外に出店します。",
            self.by_id, self.municipalities,
        )
        self.assertIsNone(result)

    def test_does_not_infer_from_unlabelled_body_text(self):
        result = extract_labeled_store_location(
            "島根県松江市で新店舗がオープンします。",
            self.by_id, self.municipalities,
        )
        self.assertIsNone(result)

    def test_enrichment_adds_store_address_without_changing_publication_status(self):
        candidate = {
            "title": "新店舗オープンのお知らせ",
            "body_excerpt": "店舗所在地：鳥取県鳥取市今町2丁目。",
            "publication_allowed": False,
            "review_status": "未確認・公開禁止",
        }
        enriched = enrich_candidate(candidate, self.by_id, self.municipalities)
        self.assertEqual(enriched["store_address"], "鳥取県鳥取市今町2丁目")
        self.assertFalse(enriched["publication_allowed"])
        self.assertEqual(enriched["review_status"], "未確認・公開禁止")

    def test_enrichment_uses_separately_fetched_article_body(self):
        candidate = {
            "title": "新店舗オープンのお知らせ",
            "description": "新店舗がオープンします。",
            "article_body_excerpt": "店舗所在地：島根県松江市殿町1番地。",
            "publication_allowed": False,
            "review_status": "未確認・公開禁止",
        }
        enriched = enrich_candidate(candidate, self.by_id, self.municipalities)
        self.assertEqual(enriched["store_address"], "島根県松江市殿町1番地")
        self.assertFalse(enriched["publication_allowed"])
        self.assertEqual(enriched["review_status"], "未確認・公開禁止")

    def test_enrichment_uses_store_opening_context_without_address_label(self):
        candidate = {
            "title": "新店舗オープンのお知らせ",
            "article_body_excerpt": "新店舗「青空カフェ」を島根県松江市にオープンします。",
        }
        enriched = enrich_candidate(candidate, self.by_id, self.municipalities)
        self.assertEqual(enriched["location_extraction"]["prefecture_id"], "shimane")
        self.assertEqual(enriched["location_extraction"]["location_type"], "contextual_municipality")

    def test_routes_unique_bare_municipality_in_store_context(self):
        result = extract_contextual_store_location(
            "新店舗「青空カフェ」を松江市にオープンします。",
            self.by_id, self.municipalities,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["prefecture_id"], "shimane")
        self.assertEqual(result["matched_municipality"], "松江市")
        self.assertEqual(result["location_type"], "contextual_municipality")

    def test_rejects_audience_city_mention_unrelated_to_store_location(self):
        candidate = {
            "title": "新潟県に初出店！ラーメン店が12月26日にオープン",
            "article_body_excerpt": "こんな方におすすめ。新潟市に住んでいる方。",
        }
        enriched = enrich_candidate(candidate, self.by_id, self.municipalities)
        self.assertNotIn("location_extraction", enriched)

    def test_contextual_city_location_requires_direct_opening_relation(self):
        result = extract_contextual_store_location(
            "新店舗「青空カフェ」を松江市にオープンします。",
            self.by_id, self.municipalities,
        )
        self.assertEqual(result["prefecture_id"], "shimane")
        self.assertEqual(result["matched_municipality"], "松江市")

    def test_does_not_route_from_municipality_name_used_as_store_branch_name(self):
        result = extract_contextual_store_location(
            "今井書店 錦町店が2027年1月31日に営業終了します。",
            self.by_id, self.municipalities,
        )
        self.assertIsNone(result)

    def test_still_routes_when_municipality_is_explicitly_used_as_location(self):
        result = extract_contextual_store_location(
            "熊本県錦町で店舗が閉店します。",
            self.by_id, self.municipalities,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["prefecture_id"], "kumamoto")
        self.assertEqual(result["matched_municipality"], "錦町")

    def test_rejects_ambiguous_bare_municipality(self):
        ambiguous = dict(self.municipalities)
        ambiguous["中央市"] = ["tokyo", "osaka"]
        result = extract_contextual_store_location(
            "新店舗を中央市にオープンします。",
            self.by_id, ambiguous,
        )
        self.assertIsNone(result)

    def test_contextual_extraction_rejects_head_office_and_generic_city_mentions(self):
        candidate = {
            "title": "新店舗オープンのお知らせ",
            "article_body_excerpt": "運営会社の本社所在地は島根県松江市殿町です。新店舗は県外に出店します。",
        }
        enriched = enrich_candidate(candidate, self.by_id, self.municipalities)
        self.assertNotIn("store_address", enriched)

    def test_contextual_extraction_rejects_multiple_prefectures_in_one_sentence(self):
        candidate = {
            "title": "新店舗オープンのお知らせ",
            "article_body_excerpt": "島根県松江市と鳥取県鳥取市に新店舗をオープンします。",
        }
        enriched = enrich_candidate(candidate, self.by_id, self.municipalities)
        self.assertNotIn("store_address", enriched)

    def test_existing_structured_address_is_not_overwritten(self):
        candidate = {
            "title": "新店舗オープン",
            "address": "島根県松江市殿町",
            "body_excerpt": "店舗所在地：鳥取県鳥取市今町。",
        }
        enriched = enrich_candidate(candidate, self.by_id, self.municipalities)
        self.assertEqual(enriched["address"], "島根県松江市殿町")


    def test_extracts_city_when_location_follows_opening_action_in_headline(self):
        candidate = {
            "title": "「エニタイムフィットネス小倉店」リニューアルオープン ドン・キホーテの2階【北九州市小倉北区】",
        }
        enriched = enrich_candidate(candidate, self.by_id, self.municipalities)
        self.assertEqual(enriched["location_extraction"]["prefecture_id"], "fukuoka")
        self.assertEqual(enriched["location_extraction"]["matched_municipality"], "北九州市小倉北区")
        self.assertEqual(enriched["location_extraction"]["location_type"], "contextual_municipality")

    def test_extracts_city_when_opening_action_follows_location_in_article(self):
        candidate = {
            "title": "名護に炭火焼き鳥店がオープン",
            "article_body_excerpt": "焼き鳥店「地葉 幸喜」（名護市幸喜、TEL 0980-43-9026）がオープンして1カ月がたった。",
        }
        enriched = enrich_candidate(candidate, self.by_id, self.municipalities)
        self.assertEqual(enriched["location_extraction"]["prefecture_id"], "okinawa")
        self.assertEqual(enriched["location_extraction"]["matched_municipality"], "名護市")

    def test_routes_unique_city_when_store_closes(self):
        candidate = {
            "title": "新潟市中央区の商業施設内の店舗が閉店します",
        }
        enriched = enrich_candidate(candidate, self.by_id, self.municipalities)
        self.assertEqual(enriched["location_extraction"]["prefecture_id"], "niigata")
        self.assertEqual(enriched["location_extraction"]["matched_municipality"], "新潟市中央区")
        self.assertEqual(enriched["location_extraction"]["location_type"], "contextual_municipality")

    def test_does_not_route_from_ambiguous_bare_ward_names(self):
        central = extract_contextual_store_location(
            "中央区万代島にあった店舗が閉店します。",
            self.by_id, self.municipalities,
        )
        kokura = extract_contextual_store_location(
            "小倉北区にクリーニング店がオープンします。",
            self.by_id, self.municipalities,
        )
        self.assertIsNone(central)
        self.assertIsNone(kokura)

    def test_routes_full_city_ward_name(self):
        result = extract_contextual_store_location(
            "北九州市小倉北区にクリーニング店がオープンします。",
            self.by_id, self.municipalities,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["prefecture_id"], "fukuoka")
        self.assertEqual(result["matched_municipality"], "北九州市小倉北区")

    def test_routes_prefecture_qualified_tokyo_ward(self):
        result = extract_contextual_store_location(
            "東京都中央区に新店舗がオープンします。",
            self.by_id, self.municipalities,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["prefecture_id"], "tokyo")

    def test_routes_unique_city_when_store_relocates(self):
        candidate = {
            "title": "クリーニング店が松江市に移転オープンします",
        }
        enriched = enrich_candidate(candidate, self.by_id, self.municipalities)
        self.assertEqual(enriched["location_extraction"]["prefecture_id"], "shimane")
        self.assertEqual(enriched["location_extraction"]["matched_municipality"], "松江市")

    def test_does_not_join_unrelated_city_and_opening_action_across_sentences(self):
        result = extract_contextual_store_location(
            "新店舗がオープンします。松江市に住んでいる方におすすめです。",
            self.by_id, self.municipalities,
        )
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
