import importlib.util
import os
import unittest
from unittest.mock import patch
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "auto_publish_openings.py"
spec = importlib.util.spec_from_file_location("auto_publish_openings", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class AutoOpeningTests(unittest.TestCase):
    def draft(self, **changes):
        row = {
            "id": "opening-1", "category": ["新店・開店"],
            "content_type": "店舗・商業施設", "status": "未確認・公開禁止",
            "freshness": "直近30日", "store_name": "テストカフェ",
            "address": "山口県山口市中央1-1-1", "municipality": "山口市",
            "body_excerpt": "テストカフェは山口市中央に新しく開店します。店舗公式のお知らせで開店日と所在地、営業開始について案内されています。",
            "identity_evidence_text": "テストカフェは山口市中央に新しく開店します。山口県山口市中央1-1-1",
            "store_name_candidates": ["テストカフェ"],
            "store_name_extraction_status": "単一候補",
            "address_candidates": ["山口県山口市中央1-1-1"],
            "address_extraction_status": "住所形式を抽出",
            "opening_action_evidence": True,
            "opening_status_evidence": "予定表現あり",
            "source_url": "https://shop.example.jp/news/open",
            "source_urls": [{"source_name": "店舗公式", "url": "https://shop.example.jp/news/open"}],
            "source_link_checks": [{"url": "https://shop.example.jp/news/open", "status": "ok", "final_url": "https://shop.example.jp/news/open"}],
            "published_date": "2026-11-20", "event_date": "2026-11-28",
        }
        row.update(changes)
        return row

    def config(self):
        return {"allowed_domains": ["example.jp"]}

    def test_complete_verified_new_opening_passes(self):
        self.assertEqual(module.eligible_reasons(self.draft(), self.config(), today=module.date(2026,11,24)), [])

    def test_recent_official_shop_listing_can_use_fetch_time_instead_of_article_date(self):
        row = self.draft(
            published_date="",
            source_record_type="official_shop_listing",
            source_checked_at="2026-11-24T00:00:00+00:00",
            event_date="2026-11-24",
            opening_status_evidence="実施済み表現あり",
        )
        self.assertEqual(
            module.eligible_reasons(row, self.config(), today=module.date(2026, 11, 24)),
            [],
        )

    def test_stale_official_shop_listing_is_blocked(self):
        row = self.draft(
            published_date="",
            source_record_type="official_shop_listing",
            source_checked_at="2026-11-20T00:00:00+00:00",
            event_date="2026-11-24",
            opening_status_evidence="実施済み表現あり",
        )
        self.assertIn(
            "公式新店一覧の確認日時が直近3日以内ではない",
            module.eligible_reasons(row, self.config(), today=module.date(2026, 11, 24)),
        )

    def test_recently_rechecked_official_opening_within_30_days_passes(self):
        row = self.draft(
            published_date="",
            source_record_type="official_shop_listing",
            source_checked_at="2026-11-28T05:38:00+00:00",
            event_date="2026-11-21",
            opening_status_evidence="実施済み表現あり",
        )
        self.assertEqual(
            module.eligible_reasons(row, self.config(), today=module.date(2026, 11, 29)),
            [],
        )

    def test_official_opening_older_than_30_days_is_blocked(self):
        row = self.draft(
            published_date="",
            source_record_type="official_shop_listing",
            source_checked_at="2026-11-28T05:38:00+00:00",
            event_date="2026-10-20",
            opening_status_evidence="実施済み表現あり",
        )
        self.assertIn(
            "開店日が不明、または対象期間外",
            module.eligible_reasons(row, self.config(), today=module.date(2026, 11, 29)),
        )

    def test_non_official_article_older_than_7_days_remains_blocked(self):
        row = self.draft(
            published_date="2026-11-20",
            event_date="2026-11-21",
            opening_status_evidence="実施済み表現あり",
        )
        self.assertIn(
            "開店日が不明、または対象期間外",
            module.eligible_reasons(row, self.config(), today=module.date(2026, 11, 29)),
        )

    def test_closed_relocation_or_renewal_category_is_blocked(self):
        for category in (["閉店"], ["移転"], ["リニューアル"], ["新店・開店", "リニューアル"]):
            with self.subTest(category=category):
                self.assertTrue(module.eligible_reasons(self.draft(category=category), self.config()))

    def test_unapproved_secondary_source_does_not_override_official_primary(self):
        row = self.draft(source_urls=[
            {"source_name":"店舗公式","url":"https://shop.example.jp/news/open"},
            {"source_name":"まとめサイト","url":"https://news.example.com/story"}
        ])
        # 自動公開の根拠は許可済み公式の主出典のみ。補助出典は根拠にしない。
        self.assertEqual(
            module.eligible_reasons(row, self.config(), today=module.date(2026,11,24)),
            [],
        )

    def test_unapproved_primary_is_blocked_even_with_official_secondary(self):
        row = self.draft(
            source_url="https://news.example.com/story",
            source_urls=[
                {"source_name":"地域メディア","url":"https://news.example.com/story"},
                {"source_name":"店舗公式","url":"https://shop.example.jp/news/open"},
            ],
            source_link_checks=[
                {"url":"https://news.example.com/story","status":"ok","final_url":"https://news.example.com/story"},
            ],
        )
        self.assertTrue(module.eligible_reasons(row, self.config()))

    def test_primary_source_must_be_in_source_list(self):
        row = self.draft(source_urls=[
            {"source_name":"店舗公式","url":"https://other.example.jp/news/open"}
        ])
        self.assertTrue(module.eligible_reasons(row, self.config()))

    def test_store_name_must_match_original_identity_evidence(self):
        row = self.draft(identity_evidence_text="別の店舗は山口県山口市中央1-1-1に開店します。")
        self.assertIn(
            "店舗名がタイトル・本文の原文と一致しない",
            module.eligible_reasons(row, self.config(), today=module.date(2026, 11, 24)),
        )

    def test_address_must_match_original_identity_evidence(self):
        row = self.draft(identity_evidence_text="テストカフェは山口県宇部市南1-2-3に開店します。")
        self.assertIn(
            "住所が本文・公式所在地の原文と一致しない",
            module.eligible_reasons(row, self.config(), today=module.date(2026, 11, 24)),
        )

    def test_missing_address_or_store_name_is_blocked(self):
        for changes in ({"address": ""}, {"store_name": ""}, {"municipality": ""}):
            with self.subTest(changes=changes):
                self.assertTrue(module.eligible_reasons(self.draft(**changes), self.config()))

    def test_unverified_source_link_is_blocked(self):
        row = self.draft(source_link_checks=[{"url":"https://shop.example.jp/news/open","status":"inconclusive"}])
        self.assertTrue(module.eligible_reasons(row, self.config()))

    def test_review_flags_and_duplicates_are_blocked(self):
        for changes in ({"review_flags":["確認が必要"]}, {"duplicate_review":"重複の可能性・要確認"}, {"manual_hold":True}):
            with self.subTest(changes=changes):
                self.assertTrue(module.eligible_reasons(self.draft(**changes), self.config()))

    def test_ambiguous_identity_or_unclear_opening_status_is_blocked(self):
        changes_list = (
            {"store_name_extraction_status": "複数候補・要確認"},
            {"store_name_candidates": ["テストカフェ", "別店舗"]},
            {"address_extraction_status": "複数候補・要確認"},
            {"address_candidates": ["山口県山口市中央1-1-1", "山口県宇部市南1-2-3"]},
            {"opening_status_evidence": "動作語のみ・状態不明"},
            {"opening_status_evidence": "開店表現なし"},
        )
        for changes in changes_list:
            with self.subTest(changes=changes):
                self.assertTrue(module.eligible_reasons(self.draft(**changes), self.config()))

    def test_address_municipality_and_opening_date_must_agree(self):
        row = self.draft(municipality="宇部市")
        self.assertTrue(module.eligible_reasons(row, self.config(), today=module.date(2026,11,24)))
        row = self.draft(event_date="2026-11-20", opening_status_evidence="予定表現あり")
        self.assertTrue(module.eligible_reasons(row, self.config(), today=module.date(2026,11,24)))
        row = self.draft(event_date="2026-11-28", opening_status_evidence="実施済み表現あり")
        self.assertTrue(module.eligible_reasons(row, self.config(), today=module.date(2026,11,24)))

    def test_redirect_to_unapproved_domain_is_blocked(self):
        row = self.draft(source_link_checks=[{
            "url": "https://shop.example.jp/news/open",
            "status": "ok",
            "final_url": "https://unrelated.example.com/landing",
        }])
        self.assertTrue(module.eligible_reasons(row, self.config()))

    def test_empty_allowlist_blocks_all(self):
        self.assertTrue(module.eligible_reasons(self.draft(), {"allowed_domains": []}))

    def test_http_source_is_blocked(self):
        row = self.draft(source_url="http://shop.example.jp/news/open")
        self.assertTrue(module.eligible_reasons(row, self.config()))

    def test_same_engine_accepts_shimane_municipality_when_explicitly_configured(self):
        row = self.draft(
            address="島根県松江市朝日町1-1",
            address_candidates=["島根県松江市朝日町1-1"],
            municipality="松江市",
            prefecture_id="shimane",
            body_excerpt="テストカフェは島根県松江市朝日町1-1に新しく開店します。公式のお知らせで開店日と所在地、営業開始について案内されています。",
            identity_evidence_text="テストカフェは島根県松江市朝日町1-1に新しく開店します。",
        )
        prefecture = {
            "id": "shimane", "name": "島根県",
            "municipalities": ["松江市", "出雲市"],
        }
        policy = {"allowed_domains": ["example.jp"]}
        self.assertEqual(
            module.eligible_reasons(row, policy, today=module.date(2026, 11, 24), prefecture=prefecture),
            [],
        )

    def test_shimane_candidate_cannot_pass_with_yamaguchi_municipalities(self):
        row = self.draft(
            address="島根県松江市朝日町1-1",
            address_candidates=["島根県松江市朝日町1-1"],
            municipality="松江市",
            prefecture_id="shimane",
        )
        prefecture = {
            "id": "shimane", "name": "島根県",
            "municipalities": ["出雲市"],
        }
        reasons = module.eligible_reasons(
            row, {"allowed_domains": ["example.jp"]},
            today=module.date(2026, 11, 24), prefecture=prefecture,
        )
        self.assertTrue(reasons)

    def test_identity_key_separates_same_store_name_between_prefectures(self):
        yamaguchi = self.draft(store_name="同名カフェ", municipality="山口市")
        shimane = self.draft(
            store_name="同名カフェ", municipality="松江市",
            prefecture_id="shimane",
        )
        self.assertNotEqual(
            module.store_identity_key(yamaguchi),
            module.store_identity_key(shimane),
        )


    def test_exact_store_identity_key_uses_municipality_name_and_date(self):
        first = self.draft(store_name="ナイスネイル", municipality="下関市", event_date="2026-11-03")
        second = dict(first, id="different-id")
        self.assertEqual(module.store_identity_key(first), module.store_identity_key(second))
        second["event_date"] = "2026-11-04"
        self.assertNotEqual(module.store_identity_key(first), module.store_identity_key(second))
        second["municipality"] = "宇部市"
        self.assertNotEqual(module.store_identity_key(first), module.store_identity_key(second))


    def test_publication_guard_allows_shimane_and_blocks_unknown_prefecture(self):
        # All 47 prefectures are publication-enabled, but the guard still
        # refuses a prefecture that is not configured/active.
        with patch.dict(os.environ, {"PREFECTURE_ID": "shimane"}):
            module.enforce_publication_scope()
        with patch.dict(os.environ, {"PREFECTURE_ID": "unknown"}):
            with self.assertRaises(SystemExit):
                module.enforce_publication_scope()

    def test_exact_user_confirmed_mihori_instagram_exception_passes_without_global_domain_allowlist(self):
        reel = "https://www.instagram.com/reel/DhPoYIvNQsr/"
        account = "https://www.instagram.com/mihori_pre_aoi/"
        row = self.draft(
            id="c8d41f6a92b7305e",
            store_name="唐揚げ専門店みほり峠 プリムールあおい店",
            store_name_candidates=["唐揚げ専門店みほり峠 プリムールあおい店"],
            address="山口県山口市葵1-4-70",
            address_candidates=["山口県山口市葵1-4-70"],
            identity_evidence_text="唐揚げ専門店みほり峠 プリムールあおい店は2026年12月21日にオープン。山口県山口市葵1-4-70。",
            source_url=reel,
            source_urls=[{"source_name":"店舗公式Instagram","url":reel}],
            source_link_checks=[{"url":reel,"status":"manual_verified","final_url":reel}],
            source_record_type="manual_verified_official_social",
            source_checked_at="2026-12-24T05:00:00+09:00",
            published_date="",
            event_date="2026-12-21",
            freshness="直近30日",
            opening_status_evidence="実施済み表現あり",
            manual_hold=False,
            review_flags=["ユーザー確認済み例外"],
            manual_publication_exception={
                "type":"user_confirmed_official_instagram_opening",
                "candidate_id":"c8d41f6a92b7305e",
                "source_url":reel,
                "account_url":account,
                "verified_at":"2026-12-24T05:00:00+09:00",
            },
        )
        self.assertEqual(
            module.eligible_reasons(row, {"allowed_domains":[]}, today=module.date(2026,12,24)),
            [],
        )

    def test_mihori_instagram_exception_does_not_apply_to_other_candidate_or_reel(self):
        reel = "https://www.instagram.com/reel/DhPoYIvNQsr/"
        row = self.draft(
            id="another-candidate",
            source_url=reel,
            source_urls=[{"source_name":"店舗公式Instagram","url":reel}],
            source_link_checks=[{"url":reel,"status":"manual_verified","final_url":reel}],
            source_record_type="manual_verified_official_social",
            source_checked_at="2026-12-24T05:00:00+09:00",
            published_date="",
            event_date="2026-12-21",
            freshness="直近30日",
            manual_hold=False,
            manual_publication_exception={
                "type":"user_confirmed_official_instagram_opening",
                "candidate_id":"c8d41f6a92b7305e",
                "source_url":reel,
                "account_url":"https://www.instagram.com/mihori_pre_aoi/",
                "verified_at":"2026-12-24T05:00:00+09:00",
            },
        )
        self.assertTrue(module.eligible_reasons(row, {"allowed_domains":[]}, today=module.date(2026,12,24)))

    def test_yamaguchi_remains_a_publication_target(self):
        with patch.dict(os.environ, {"PREFECTURE_ID": "yamaguchi"}):
            module.enforce_publication_scope()

if __name__ == "__main__":
    unittest.main()
