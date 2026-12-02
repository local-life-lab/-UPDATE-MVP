import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "prefecture_appraisal.py"
spec = importlib.util.spec_from_file_location("prefecture_appraisal", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PrefectureAppraisalTests(unittest.TestCase):
    def test_shimane_candidate_uses_shimane_municipalities(self):
        result = module.appraise_candidate({
            "title": "【松江市】新しいカフェがオープン",
            "body_excerpt": "島根県松江市にカフェ「青空」が2026年11月29日にオープンしました。地域の新しい飲食店です。",
            "published_date": "2026-11-30",
        }, "shimane", today=__import__("datetime").date(2026, 11, 30))
        self.assertEqual(result["municipality"], "松江市")
        self.assertEqual(result["municipality_basis"], "見出しで確認")
        self.assertNotIn("県内の市町村・所在地を確認できない", result["reasons"])

    def test_tottori_candidate_is_excluded_for_shimane(self):
        result = module.appraise_candidate({
            "title": "【鳥取県鳥取市】新店舗がオープン",
            "body_excerpt": "鳥取県鳥取市に新しい店舗がオープンしました。店舗情報を紹介します。",
            "published_date": "2026-11-30",
        }, "shimane", today=__import__("datetime").date(2026, 11, 30))
        self.assertEqual(result["decision"], "除外")
        self.assertIn("鳥取県", result["reasons"][0])

    def test_yamaguchi_location_is_excluded_for_shimane_even_if_source_is_official(self):
        result = module.appraise_candidate({
            "title": "ゆめタウン防府に新店舗がオープン",
            "body_excerpt": "山口県防府市に新しい店舗がオープンしました。店舗の詳細を紹介します。",
            "published_date": "2026-11-30",
        }, "shimane", today=__import__("datetime").date(2026, 11, 30))
        self.assertEqual(result["decision"], "除外")

    def test_outside_prefecture_address_later_in_full_body_is_excluded(self):
        body = "店舗ニュースのお知らせです。" + ("詳細情報を掲載します。" * 20) + "所在地は岡山県岡山市北区です。新店舗がオープンしました。"
        result = module.appraise_candidate({
            "title": "新店舗オープンのお知らせ",
            "body_excerpt": body,
            "published_date": "2026-11-30",
        }, "shimane", today=__import__("datetime").date(2026, 11, 30))
        self.assertEqual(result["decision"], "除外")
        self.assertTrue(any("岡山県" in reason for reason in result["reasons"]))

    def test_known_outside_prefecture_store_aliases_are_excluded(self):
        cases = [
            ("ゆめタウン行橋に新店舗がオープン", "福岡県"),
            ("ゆめマート春の町に新店舗がオープン", "福岡県"),
            ("天満屋ハピーズ西大寺ショップがオープン", "岡山県"),
            ("ゆめタウン防府に新店舗がオープン", "山口県"),
        ]
        for title, expected_prefecture in cases:
            with self.subTest(title=title):
                result = module.appraise_candidate({
                    "title": title,
                    "body_excerpt": "新しい店舗がオープンしました。詳しい店舗情報をお知らせします。",
                    "published_date": "2026-11-30",
                }, "shimane", today=__import__("datetime").date(2026, 11, 30))
                self.assertEqual(result["decision"], "除外")
                self.assertTrue(any(expected_prefecture in reason for reason in result["reasons"]))

    def test_outside_location_aliases_are_loaded_from_prefecture_config(self):
        config = module.load_config()
        aliases = config["prefectures"]["shimane"]["outside_location_aliases"]
        self.assertEqual(aliases["行橋"], "福岡県")
        self.assertEqual(aliases["防府"], "山口県")
        result = module.appraise_candidate({
            "title": "ゆめタウン行橋に新店舗がオープン",
            "body_excerpt": "新しい店舗がオープンしました。詳しい店舗情報をお知らせします。",
            "published_date": "2026-11-30",
        }, "shimane", today=__import__("datetime").date(2026, 11, 30))
        self.assertEqual(result["decision"], "除外")

    def test_shopping_centre_wide_renewal_is_excluded_from_store_news(self):
        result = module.appraise_candidate({
            "title": "9月17日（木）「ゆめタウン出雲」リニューアルオープン",
            "body_excerpt": "",
            "published_date": "2026-09-04",
        }, "shimane", source={
            "type": "corporate_news",
            "location_aliases": {"ゆめタウン出雲": "出雲市"},
        }, today=__import__("datetime").date(2026, 12, 2))
        self.assertEqual(result["decision"], "除外")
        self.assertEqual(result["content_type"], "商業施設全体の改装")
        self.assertIn(
            "商業施設全体のリニューアル告知（個別店舗の開店・閉店・移転・改装ではない）",
            result["reasons"],
        )

    def test_individual_shop_renewal_inside_a_facility_is_not_auto_excluded(self):
        result = module.appraise_candidate({
            "title": "カフェ青空がゆめタウン出雲にリニューアルオープン",
            "body_excerpt": "島根県出雲市のカフェ青空が店舗を改装し、2026年12月10日にリニューアルオープンします。新しい店内で営業します。",
            "published_date": "2026-12-01",
        }, "shimane", source={
            "type": "corporate_news",
            "location_aliases": {"ゆめタウン出雲": "出雲市"},
        }, today=__import__("datetime").date(2026, 12, 2))
        self.assertNotEqual(result["content_type"], "商業施設全体の改装")
        self.assertNotIn(
            "商業施設全体のリニューアル告知（個別店舗の開店・閉店・移転・改装ではない）",
            result["reasons"],
        )

    def test_event_is_excluded(self):
        result = module.appraise_candidate({
            "title": "松江市でマルシェイベント開催",
            "body_excerpt": "松江市で期間限定のイベントを開催します。",
        }, "shimane")
        self.assertEqual(result["decision"], "除外")

    def test_new_open_headline_for_temporary_popup_is_excluded(self):
        cases = [
            "新店舗ではなく、期間限定のポップアップストアとして出店します。",
            "商業施設内でPOP UPを開催し、週末のみ出展します。",
            "マルシェに期間限定で出店する催事のお知らせです。",
        ]
        for body in cases:
            with self.subTest(body=body):
                result = module.appraise_candidate({
                    "title": "松江市に新しいショップがNEW OPEN",
                    "body_excerpt": body,
                    "published_date": "2026-11-30",
                }, "shimane", today=__import__("datetime").date(2026, 11, 30))
                self.assertEqual(result["decision"], "除外")
                self.assertEqual(result["content_type"], "イベント・催事")
                self.assertTrue(any(term in " ".join(result["reasons"]) for term in ("イベント・催事", "ポップアップ・催事出店")))

    def test_jr_shamine_matsue_alias_confirms_matsue_location(self):
        result = module.appraise_candidate({
            "title": "新業態 one MARUI がシャミネ松江改札前にオープン",
            "body_excerpt": "JR松江駅直結のショッピングセンター「シャミネ松江」にスーパーマーケットがオープンします。",
            "published_date": "2026-11-17",
        }, "shimane", source={
            "type": "corporate_news",
            "location_aliases": {"シャミネ松江": "松江市"},
        }, today=__import__("datetime").date(2026, 11, 30))
        self.assertEqual(result["municipality"], "松江市")
        self.assertEqual(result["municipality_basis"], "公式記事内の施設名・所在地対応で確認")
        self.assertNotIn("県内の市町村・所在地を確認できない", result["reasons"])

    def test_official_facility_alias_takes_precedence_over_multiple_company_addresses(self):
        result = module.appraise_candidate({
            "title": "one MARUI がシャミネ松江にオープン",
            "body_excerpt": "運営会社の本社は島根県出雲市です。新店舗「one MARUI」はシャミネ松江内に開店します。店舗の所在地は島根県松江市朝日町です。",
            "published_date": "2026-11-30",
        }, "shimane", source={
            "type": "corporate_news",
            "location_aliases": {"シャミネ松江": "松江市"},
        }, today=__import__("datetime").date(2026, 11, 30))
        self.assertEqual(result["municipality"], "松江市")
        self.assertEqual(result["municipality_basis"], "公式記事内の施設名・所在地対応で確認")

    def test_in_store_brand_introduction_is_excluded_even_with_new_open_headline(self):
        result = module.appraise_candidate({
            "title": "「shu uemura」12月4日 NEW OPEN",
            "body_excerpt": "フルーツギャザリングの既存ショップ内でブランド「shu uemura」の取り扱いを開始します。ブランドの新しいコーナーを設置します。",
            "published_date": "2026-11-30",
        }, "shimane", source={
            "type": "commercial_facility_shop_news",
            "default_municipality": "松江市",
        }, today=__import__("datetime").date(2026, 11, 30))
        self.assertEqual(result["decision"], "除外")
        self.assertIn(
            "既存店舗内のブランド追加・商品取扱開始（独立した店舗の開店ではない）",
            result["reasons"],
        )

    def test_shamine_existing_shop_listing_is_excluded_despite_new_open_headline(self):
        result = module.appraise_candidate({
            "title": "NEW フルーツギャザリング ショップニュース ファッション「shu uemura」12月4日 NEW OPEN",
            "body_excerpt": "「shu uemura」12月4日 NEW OPEN。シュウ ウエムラの使命。取り扱い中のショップ ファッション・くらしのサポート館 〒690-0003 島根県松江市朝日町伊勢宮472番地2",
            "published_date": "2026-11-30",
        }, "shimane", source={
            "type": "commercial_facility_shop_news",
            "default_municipality": "松江市",
        }, today=__import__("datetime").date(2026, 11, 30))
        self.assertEqual(result["decision"], "除外")
        self.assertIn(
            "既存店舗内のブランド追加・商品取扱開始（独立した店舗の開店ではない）",
            result["reasons"],
        )

    def test_explicit_standalone_new_store_is_not_flagged_as_in_store_brand(self):
        result = module.appraise_candidate({
            "title": "新店舗としてブランドXの独立店舗がオープン",
            "body_excerpt": "松江市に新店舗としてブランドXの独立店舗を2026年12月4日にオープンします。新規出店のお知らせです。",
            "published_date": "2026-11-30",
        }, "shimane", source={
            "type": "commercial_facility_shop_news",
            "default_municipality": "松江市",
        }, today=__import__("datetime").date(2026, 11, 30))
        self.assertNotIn(
            "既存店舗内のブランド・取扱開始の可能性。独立した新店舗か人手確認が必要",
            result["reasons"],
        )

    def test_product_menu_and_campaign_only_announcements_are_excluded(self):
        cases = [
            ("新商品がNEW OPEN記念で登場", "新商品を販売開始します。店舗の新規開店ではありません。"),
            ("人気カフェに新メニュー登場", "季節限定メニューの販売を開始します。"),
            ("ショップで冬のキャンペーン開催", "全品割引とクーポン配布のお知らせです。"),
        ]
        for title, body in cases:
            with self.subTest(title=title):
                result = module.appraise_candidate({
                    "title": title,
                    "body_excerpt": body,
                    "published_date": "2026-11-30",
                }, "shimane", today=__import__("datetime").date(2026, 11, 30))
                self.assertEqual(result["decision"], "除外")
                self.assertIn(
                    result["content_type"],
                    {"商品・メニュー・販促告知", "イベント・催事"},
                )

    def test_real_standalone_store_opening_with_menu_mention_is_not_promotion_excluded(self):
        result = module.appraise_candidate({
            "title": "松江市に新店舗カフェ青空が12月4日オープン",
            "body_excerpt": "島根県松江市に新店舗としてカフェ青空がオープンします。開店記念に限定メニューも提供します。",
            "published_date": "2026-11-30",
        }, "shimane", today=__import__("datetime").date(2026, 11, 30))
        self.assertNotEqual(result["decision"], "除外")
        self.assertNotEqual(result["content_type"], "商品・メニュー・販促告知")

    def test_missing_body_or_location_is_held_not_published(self):
        result = module.appraise_candidate({
            "title": "新しいカフェがオープン",
            "body_excerpt": "",
        }, "shimane")
        self.assertEqual(result["decision"], "保留")
        self.assertTrue(result["reasons"])


if __name__ == "__main__":
    unittest.main()
