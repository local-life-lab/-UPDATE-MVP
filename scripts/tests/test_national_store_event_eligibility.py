import unittest

try:
    from scripts.national_store_event_eligibility import classify_store_event_eligibility
except ImportError:
    from national_store_event_eligibility import classify_store_event_eligibility


class NationalStoreEventEligibilityTests(unittest.TestCase):
    def test_physical_cafe_opening_is_eligible(self):
        status, reason = classify_store_event_eligibility({
            "title": "松江市に新しいカフェがオープン",
            "description": "駅前に実店舗を開店します。",
        })
        self.assertEqual(status, "eligible")
        self.assertEqual(reason, "physical_store_and_movement_evidence")

    def test_named_bookstore_branch_closure_is_eligible(self):
        status, _ = classify_store_event_eligibility({
            "title": "今井書店 錦町店が2027年1月31日に営業終了します。",
        })
        self.assertEqual(status, "eligible")

    def test_golf_tournament_opening_is_excluded(self):
        status, reason = classify_store_event_eligibility({
            "title": "ゴルフ大会オープンが開幕",
            "description": "大会の結果を紹介します。",
        })
        self.assertEqual(status, "excluded")
        self.assertEqual(reason, "sports_or_competition")

    def test_product_launch_is_excluded(self):
        status, reason = classify_store_event_eligibility({
            "title": "新商品を発売、全国で販売開始",
        })
        self.assertEqual(status, "excluded")
        self.assertEqual(reason, "product_or_service_launch")

    def test_online_store_only_opening_is_excluded(self):
        status, reason = classify_store_event_eligibility({
            "title": "公式オンラインストアをオープン",
        })
        self.assertEqual(status, "excluded")
        self.assertEqual(reason, "online_only_business")

    def test_temporary_pop_up_is_excluded(self):
        status, reason = classify_store_event_eligibility({
            "title": "駅ビルに期間限定ポップアップショップがオープン",
        })
        self.assertEqual(status, "excluded")
        self.assertEqual(reason, "temporary_or_pop_up_shop")

    def test_ambiguous_commercial_facility_is_kept_for_review(self):
        status, reason = classify_store_event_eligibility({
            "title": "大型複合施設が来春オープン",
        })
        self.assertEqual(status, "review_required")
        self.assertEqual(reason, "commercial_facility_context_needs_review")

    def test_branch_name_iwade_store_is_not_a_store_opening_action(self):
        status, reason = classify_store_event_eligibility({
            "title": "ウイング岩出店（和歌山県）の来店レポート",
            "description": "店舗の来店レポートを紹介します。",
        })
        self.assertEqual(status, "excluded")
        self.assertEqual(reason, "no_actual_store_movement")

    def test_explicit_new_store_opening_action_remains_eligible(self):
        status, reason = classify_store_event_eligibility({
            "title": "和歌山県岩出市にカフェを新規出店します",
        })
        self.assertEqual(status, "eligible")
        self.assertEqual(reason, "physical_store_and_movement_evidence")

    def test_feed_category_is_not_evidence_of_store_movement(self):
        status, reason = classify_store_event_eligibility({
            "title": "ウイング岩出店（和歌山県）の来店レポート",
            "description": "店舗の来店レポートを紹介します。",
            "categories": ["新店・開店"],
        })
        self.assertEqual(status, "excluded")
        self.assertEqual(reason, "no_actual_store_movement")

    def test_generic_omise_word_is_not_a_named_store(self):
        status, reason = classify_store_event_eligibility({
            "title": "お店屋さんオープン！",
        })
        self.assertEqual(status, "review_required")
        self.assertEqual(reason, "store_context_not_confirmed")

    def test_ski_resort_opening_is_excluded(self):
        status, reason = classify_store_event_eligibility({
            "title": "島根県飯南町のスキー場が12月18日にオープン",
            "description": "スキー場で今シーズンの営業を開始します。",
        })
        self.assertEqual(status, "excluded")
        self.assertEqual(reason, "seasonal_recreation_facility")

    def test_market_festival_is_excluded_even_when_food_shops_are_mentioned(self):
        status, reason = classify_store_event_eligibility({
            "title": "山口市でクリスマスマーケット開催、飲食店も出店",
            "description": "週末限定のイベントを開催します。",
        })
        self.assertEqual(status, "excluded")
        self.assertEqual(reason, "temporary_market_or_festival")

    def test_store_move_mentioned_inside_market_article_requires_review(self):
        status, reason = classify_store_event_eligibility({
            "title": "洋菓子店が移転前最後のマルシェを開催",
        })
        self.assertEqual(status, "review_required")
        self.assertEqual(reason, "store_movement_embedded_in_temporary_event")

    def test_open_campus_is_excluded(self):
        status, reason = classify_store_event_eligibility({
            "title": "大学でオープンキャンパスを開催",
            "description": "来場者を募集します。",
        })
        self.assertEqual(status, "excluded")
        self.assertEqual(reason, "public_or_education_facility")


if __name__ == "__main__":
    unittest.main()
