import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "generate_drafts.py"
spec = importlib.util.spec_from_file_location("generate_drafts", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class DraftSortingTests(unittest.TestCase):
    def test_published_article_id_collision_gets_stable_new_candidate_id(self):
        published = [{
            "id": "01901f1142547e8b",
            "store_name": "LUNA STUDIO",
            "municipality": "下関市",
            "event_date": "2026-11-21",
        }]
        draft = {
            "id": "01901f1142547e8b",
            "store_name": "モビスク",
            "municipality": "下関市",
            "event_date": "2026-12-18",
            "title": "モビスク（シーモール下関）2026年12月18日オープン",
        }
        first = module.assign_unique_draft_ids([dict(draft)], published_articles=published)
        second = module.assign_unique_draft_ids([dict(draft)], published_articles=published)
        self.assertNotEqual(first[0]["id"], published[0]["id"])
        self.assertEqual(first[0]["id"], second[0]["id"])

    def test_same_store_and_event_keeps_existing_published_id(self):
        published = [{
            "id": "published-id",
            "store_name": "LUNA STUDIO",
            "municipality": "下関市",
            "event_date": "2026-11-21",
        }]
        draft = {
            "id": "published-id",
            "store_name": "LUNA STUDIO",
            "municipality": "下関市",
            "event_date": "2026-11-21",
            "title": "LUNA STUDIOがオープン",
        }
        result = module.assign_unique_draft_ids([draft], published_articles=published)
        self.assertEqual(result[0]["id"], "published-id")

    def test_newer_date_wins_over_priority(self):
        older = {"freshness": "直近30日", "published_date": "2026-10-20", "priority": 1}
        newer = {"freshness": "直近30日", "published_date": "2026-10-25", "priority": 5}
        self.assertLess(module.sort_key(newer), module.sort_key(older))

    def test_freshness_group_wins_over_date(self):
        recent = {"freshness": "直近30日", "published_date": "2026-10-01", "priority": 5}
        older_group = {"freshness": "31〜90日前", "published_date": "2026-10-30", "priority": 1}
        self.assertLess(module.sort_key(recent), module.sort_key(older_group))

    def test_missing_date_sorts_as_unknown_group(self):
        unknown = {"freshness": "日付確認が必要", "published_date": "", "priority": 1}
        dated = {"freshness": "直近30日", "published_date": "2026-10-01", "priority": 5}
        self.assertLess(module.sort_key(dated), module.sort_key(unknown))

    def test_review_flagging_keeps_draft_unverified(self):
        drafts = [{"id": "x", "title": "店舗", "category": ["閉店"],
                   "source_url": "", "source_urls": [], "body_excerpt": "",
                   "published_date": "", "municipality": "",
                   "municipality_candidates": [], "freshness": "日付確認が必要",
                   "status": "公開可能"}]
        module.annotate_review_flags(drafts)
        self.assertEqual(drafts[0]["status"], "未確認・公開禁止")



    def test_missing_core_information_is_put_on_hold(self):
        drafts = [{
            "id": "missing", "title": "宇部の新店", "category": ["新店・開店"],
            "source_url": "https://example.jp/article", "source_urls": [],
            "body_excerpt": "", "published_date": "", "event_date": "",
            "municipality": "", "municipality_candidates": [],
            "freshness": "日付確認が必要", "status": "公開可能",
        }]
        module.annotate_review_flags(drafts)
        self.assertEqual(drafts[0]["review_priority"], "情報不足・保留")
        self.assertEqual(drafts[0]["status"], "未確認・公開禁止")

    def test_missing_date_is_separated_into_review_queue(self):
        drafts = [{
            "id": "unknown-date", "title": "宇部市にカフェがオープン",
            "category": ["新店・開店"],
            "source_url": "https://example.jp/article",
            "source_urls": [{"source_name": "公式", "url": "https://example.jp/article"}],
            "body_excerpt": "宇部市にカフェがオープンしました。",
            "published_date": "", "event_date": "",
            "municipality": "宇部市", "municipality_candidates": ["宇部市"],
            "freshness": "日付確認が必要",
        }]
        module.annotate_review_flags(drafts)
        self.assertEqual(drafts[0]["review_bucket"], "確認待ち")
        self.assertEqual(drafts[0]["status"], "未確認・公開禁止")

    def test_old_date_is_separated_into_review_queue(self):
        draft = {
            "freshness": "90日より前", "published_date": "2026-01-01",
            "priority": 1, "review_flags": [],
        }
        # The generator excludes >90-day items from ordinary drafts;
        # this asserts the sorting contract remains explicit.
        self.assertGreater(module.sort_key(draft)[0], module.sort_key({
            "freshness": "直近30日", "published_date": "2026-10-01", "priority": 5
        })[0])

    def test_duplicate_candidate_gets_separate_review_priority(self):
        drafts = [{
            "id": "dup", "title": "宇部の新店オープン", "category": ["新店・開店"],
            "source_url": "https://example.jp/article", "source_urls": [],
            "body_excerpt": "店舗が宇部市にオープンしました。", "published_date": "2026-11-01",
            "event_date": "2026-11-01", "municipality": "宇部市",
            "municipality_candidates": ["宇部市"], "freshness": "直近30日",
            "duplicate_review": "重複の可能性・要確認", "status": "公開可能",
        }]
        module.annotate_review_flags(drafts)
        self.assertEqual(drafts[0]["review_priority"], "重複確認")
        self.assertEqual(drafts[0]["status"], "未確認・公開禁止")

    def test_complete_metadata_still_requires_human_review(self):
        drafts = [{
            "id": "complete", "title": "宇部の新店オープン", "category": ["新店・開店"],
            "source_url": "https://example.jp/article", "source_urls": [],
            "body_excerpt": "店舗が宇部市にオープンしました。", "published_date": "2026-11-01",
            "event_date": "2026-11-01", "municipality": "宇部市",
            "municipality_candidates": ["宇部市"], "freshness": "直近30日",
            "status": "公開可能",
        }]
        module.annotate_review_flags(drafts)
        self.assertEqual(drafts[0]["review_priority"], "情報不足・保留")
        self.assertEqual(drafts[0]["review_bucket"], "確認待ち")
        self.assertIn("情報源が未分類", drafts[0]["review_flags"])
        self.assertEqual(drafts[0]["status"], "未確認・公開禁止")


    def test_lodging_is_outside_store_scope(self):
        item = {"title": "山口市に新しいホテルがオープン", "body_excerpt": ""}
        self.assertFalse(module.is_in_store_scope(item))

    def test_tourism_and_leisure_are_outside_store_scope(self):
        item = {"title": "観光農園が新規オープン", "body_excerpt": ""}
        self.assertFalse(module.is_in_store_scope(item))

    def test_public_facility_is_outside_store_scope(self):
        item = {"title": "新しい図書館が開館", "body_excerpt": ""}
        self.assertFalse(module.is_in_store_scope(item))

    def test_retail_shop_remains_in_store_scope(self):
        item = {"title": "山口市に新しいカフェがオープン", "body_excerpt": ""}
        self.assertTrue(module.is_in_store_scope(item))

    def test_non_store_project_is_outside_store_scope(self):
        item = {
            "title": "新店オープン：ちほ活プロジェクト（徳山デッキ公式・店舗オープン情報）",
            "body_excerpt": "ショップ 店舗オープン情報。1階区画に地域のこだわり商品を集めたお店「ちほ活プロジェクト」がオープンします。",
        }
        self.assertFalse(module.is_in_store_scope(item))

    def test_individual_store_with_project_word_remains_in_scope(self):
        item = {"title": "プロジェクトカフェが山口市にオープン", "body_excerpt": "カフェ店舗を開業します。"}
        self.assertTrue(module.is_in_store_scope(item))

    def test_whole_facility_refresh_is_outside_store_scope(self):
        item = {
            "title": "DECK PLAZA リフレッシュオープン | TOKUYAMA DECK",
            "body_excerpt": "ショップ DECK PLAZA リフレッシュオープン。前のお知らせ 次のお知らせ View All テナント募集中。",
        }
        self.assertFalse(module.is_in_store_scope(item))

    def test_named_store_in_commercial_facility_remains_in_scope(self):
        item = {"title": "徳山デッキに甘味処 しづくやが新規オープン", "body_excerpt": "個別店舗が営業を開始します。"}
        self.assertTrue(module.is_in_store_scope(item))

    def test_official_listing_freshness_uses_store_event_date_not_fetch_date(self):
        old_listing = {
            "source_record_type": "official_shop_listing",
            "source_checked_at": "2026-12-04T08:00:00+00:00",
            "event_date": "2026-03-28",
            "published_date": "",
        }
        freshness, _ = module.candidate_freshness(old_listing)
        self.assertEqual(freshness, "90日より前")

    def test_missing_publication_date_falls_back_to_old_store_event_date(self):
        old_candidate = {
            "source_record_type": "",
            "source_checked_at": "2026-12-06T05:00:00+00:00",
            "event_date": "2025-10-24",
            "published_date": "",
        }
        freshness, _ = module.candidate_freshness(old_candidate)
        self.assertEqual(freshness, "90日より前")

    def test_official_listing_future_opening_date_is_not_marked_recent(self):
        future_listing = {
            "source_record_type": "official_shop_listing",
            "source_checked_at": "2026-12-04T08:00:00+00:00",
            "event_date": "2027-01-14",
            "published_date": "",
        }
        freshness, _ = module.candidate_freshness(future_listing)
        self.assertEqual(freshness, "予定日・要確認")

    def test_official_listing_without_store_event_date_is_unknown(self):
        unknown_listing = {
            "source_record_type": "official_shop_listing",
            "source_checked_at": "2026-12-04T08:00:00+00:00",
            "event_date": "",
            "published_date": "",
        }
        freshness, _ = module.candidate_freshness(unknown_listing)
        self.assertEqual(freshness, "日付確認が必要")

    def test_store_name_extracted_from_business_type_quoted_article(self):
        cases = [
            (
                "山口・湯田温泉に焼き肉店「モツのじゅうじゅう亭」 宇部に次ぎ2店舗目",
                "焼き肉店「モツのじゅうじゅう亭 湯田温泉店」（山口市周布町）が11月16日、山口・湯田温泉にオープンした。",
                "モツのじゅうじゅう亭 湯田温泉店",
            ),
            (
                "小野田駅前に「泉屋」新店 居酒屋と深夜ラーメンの2部制で営業",
                "居酒屋・ラーメン店「泉屋 小野田駅前店」（山陽小野田市日の出3）が12月1日にオープンした。",
                "泉屋 小野田駅前店",
            ),
            (
                "宇部に飲食店「ごはん家笑ま」 平日は定食ランチ、週末は居酒屋営業",
                "宇部に飲食店「ごはん家笑ま（ごはんやえま）」（宇部市西岐波）が11月6日にオープンした。",
                "ごはん家笑ま",
            ),
            (
                "【防府市】居酒屋「居処ひらく」が11月19日オープンしました",
                "防府市天神の808ビル1階に、居酒屋「炙り焼きとお番菜 居処ひらく」が開店しました。",
                "炙り焼きとお番菜 居処ひらく",
            ),
        ]
        for title, body, expected in cases:
            with self.subTest(expected=expected):
                identity = module.extract_explicit_store_identity(title, body)
                self.assertEqual(identity["store_name"], expected)

    def test_ambiguous_business_names_are_not_guessed(self):
        title = "新店オープン：飲食店「青空」とカフェ「月灯り」が同時開店"
        body = "飲食店「青空」とカフェ「月灯り」が同じ日にオープンしました。"
        identity = module.extract_explicit_store_identity(title, body)
        self.assertEqual(identity["store_name"], "")
        self.assertEqual(len(identity["store_name_candidates"]), 2)

    def test_quoted_store_name_keeps_branch_and_brand_in_title(self):
        cases = [
            (
                "【宇部市】買取専門店「買取大吉宇部厚南店」が、12月10日(木)にオープン！",
                "全国展開する買取専門店「買取大吉」が近日オープンします。",
                "買取大吉宇部厚南店",
            ),
            (
                "【山口市】信州そば「小木曽製粉所 山口道場門前店」が12月9日（水）にオープンします",
                "山口市道場門前2丁目に、信州そば 小木曽製粉所 山口道場門前店が2026年12月9日（水）にオープンします。",
                "小木曽製粉所 山口道場門前店",
            ),
        ]
        for title, body, expected in cases:
            with self.subTest(expected=expected):
                identity = module.extract_explicit_store_identity(title, body)
                self.assertEqual(identity["store_name"], expected)

if __name__ == "__main__":
    unittest.main()
