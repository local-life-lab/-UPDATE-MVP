import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "collect_rss.py"
spec = importlib.util.spec_from_file_location("collect_rss", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class RssExclusionDiagnosticsTests(unittest.TestCase):
    def test_yamaguchi_prefecture_official_press_release_feed_is_configured(self):
        source = next((item for item in module.RSS_SOURCES if item['name'] == '山口県公式・報道発表'), None)
        self.assertIsNotNone(source)
        self.assertEqual(source['url'], 'https://www.pref.yamaguchi.lg.jp/rss/10/list10.xml')
        self.assertEqual(source['area'], ['山口県内'])

    def test_reason_identifies_excluded_public_title(self):
        self.assertEqual(
            module.exclusion_reason("山口市役所が営業終了", ""),
            "excluded_title_keyword:市役所",
        )

    def test_reason_identifies_homepage_notice(self):
        self.assertEqual(
            module.exclusion_reason("店舗公式サイトをリニューアル", ""),
            "website_or_homepage",
        )

    def test_open_lab_training_course_is_not_a_store_opening(self):
        self.assertEqual(
            module.exclusion_reason(
                "オープンラボを活用した「レトルト食品加工技術講座」を開講します！",
                "オープンラボを活用し、食品加工技術の講座を開講します。",
            ),
            "non_store_opening_phrase:オープンラボ",
        )

    def test_real_shop_with_open_lab_word_is_not_blocked_when_commercial_context_exists(self):
        self.assertEqual(
            module.exclusion_reason(
                "宇部にオープンラボカフェが新規オープン",
                "オープンラボカフェという飲食店が開店します。",
            ),
            "",
        )

    def test_relevant_store_opening_is_not_excluded(self):
        self.assertEqual(
            module.exclusion_reason("宇部に新しいパン店がオープン", ""),
            "",
        )

    def test_no_store_movement_keyword_is_identified(self):
        self.assertEqual(
            module.exclusion_reason("山口市でイベント開催", ""),
            "no_store_movement_keyword",
        )

    def test_foreign_syndicated_content_is_identified(self):
        self.assertEqual(
            module.exclusion_reason("宇部に新店オープン", "横浜経済新聞から転載"),
            "foreign_syndicated_content",
        )

    def test_body_only_opening_is_accepted_and_classified(self):
        title = "宇部にカフェ＆デリ「にくとはな」 肉料理メインに"
        description = "カフェ＆デリ「にくとはな」が10月23日、宇部にオープンした。"
        self.assertEqual(module.exclusion_reason(title, description), "")
        self.assertIn("新店・開店", module.classify_text(description))

    def test_body_only_studio_opening_is_accepted(self):
        title = "宇部・恩田にピラティススタジオ「UNO」 マシン完備"
        description = "女性専用ピラティススタジオが10月1日、宇部にオープンした。"
        self.assertEqual(module.exclusion_reason(title, description), "")

    def test_anniversary_story_is_not_treated_as_new_opening(self):
        title = "宇部のハード系パン店「アルメリア」が1周年"
        description = "パン店がオープンから1周年を迎えた。"
        self.assertEqual(
            module.exclusion_reason(title, description),
            "anniversary_existing_store",
        )

    def test_event_with_shop_venue_is_not_accepted_as_opening(self):
        title = "おのだサンパークでグルメフェスタ始まる"
        description = "イベントが商業施設で開催された。"
        self.assertEqual(
            module.exclusion_reason(title, description),
            "no_store_movement_keyword",
        )

    def test_body_only_opening_does_not_override_public_title_exclusion(self):
        title = "宇部市役所に新サービス"
        description = "新サービスがオープンした。"
        self.assertEqual(
            module.exclusion_reason(title, description),
            "excluded_title_keyword:市役所",
        )


    def test_date_from_title_extracts_explicit_yamaguchi_news_date(self):
        parsed = module.date_from_title("2024/02/16 06:00 市民がつくるブックマンション開店")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.date().isoformat(), "2024-02-16")

    def test_date_from_title_supports_japanese_date_format(self):
        parsed = module.date_from_title("2026年12月04日 新しいカフェがオープン")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.date().isoformat(), "2026-12-04")

    def test_date_from_title_does_not_extract_store_opening_date_from_middle(self):
        self.assertIsNone(module.date_from_title("新店オープン 2026/12/04 カフェ"))

    def test_date_from_title_rejects_invalid_calendar_date(self):
        self.assertIsNone(module.date_from_title("2026/02/30 店舗オープン"))

    def test_date_from_title_rejects_two_digit_year(self):
        self.assertIsNone(module.date_from_title("26/12/04 店舗オープン"))

    def test_is_excluded_remains_boolean_compatible(self):
        self.assertTrue(module.is_excluded("山口市役所の公式サイトをリニューアル", ""))
        self.assertFalse(module.is_excluded("宇部に新しいパン店がオープン", ""))


if __name__ == "__main__":
    unittest.main()
