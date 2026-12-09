import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "generate_drafts.py"
spec = importlib.util.spec_from_file_location("generate_drafts_identity", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class OpeningIdentityExtractionTests(unittest.TestCase):
    def test_single_store_and_explicit_address_are_extracted(self):
        result = module.extract_explicit_store_identity(
            "山口市に「青空カフェ」が11月28日オープン",
            "青空カフェは山口県山口市中央1-2-3に11月28日オープンします。",
        )
        self.assertEqual(result["store_name"], "青空カフェ")
        self.assertEqual(result["store_name_extraction_status"], "単一候補")
        self.assertEqual(result["address"], "山口県山口市中央1-2-3")
        self.assertEqual(result["municipality"], "山口市")
        self.assertEqual(result["opening_status_evidence"], "予定表現あり")

    def test_quoted_store_name_with_slash_date_is_extracted_from_title(self):
        result = module.extract_explicit_store_identity(
            "【山口市】ウォンツ山口黒川店の店内に100円ショップ「ワッツウィズ」が10/22（木）にオープンしました",
            "",
        )
        self.assertEqual(result["store_name"], "ワッツウィズ")
        self.assertEqual(result["store_name_extraction_status"], "単一候補")

    def test_unique_title_store_name_beats_other_quoted_names_in_body(self):
        result = module.extract_explicit_store_identity(
            "【山口市】ウォンツ山口黒川店の店内に100円ショップ「ワッツウィズ」が10/22（木）にオープンしました",
            "ウォンツ山口黒川店の店内に「ワッツウィズ 山口黒川ウォンツ店」が開店しました。"
            "既存店舗「ウォンツ山口黒川店」の案内も掲載されています。",
        )
        self.assertEqual(result["store_name"], "ワッツウィズ 山口黒川ウォンツ店")
        self.assertEqual(result["store_name_candidates"], ["ワッツウィズ 山口黒川ウォンツ店"])
        self.assertEqual(result["store_name_extraction_status"], "単一候補")

    def test_unquoted_branch_name_in_title_is_extracted(self):
        result = module.extract_explicit_store_identity(
            "【山口市】ワッツウィズ 平川アルク店が2026年11月12日オープン",
            "株式会社ワッツの新店舗として、ワッツウィズ 平川アルク店がオープンしました。",
        )
        self.assertEqual(result["store_name"], "ワッツウィズ 平川アルク店")
        self.assertEqual(result["store_name_candidates"], ["ワッツウィズ 平川アルク店"])
        self.assertEqual(result["store_name_extraction_status"], "単一候補")

    def test_date_prefixed_newspaper_headline_extracts_store_name_without_particle(self):
        result = module.extract_explicit_store_identity(
            "2026/10/30 06:00 ケーズデンキ山口店あす１０月２９日オープン山口県内３店目",
            "",
        )
        self.assertEqual(result["store_name"], "ケーズデンキ山口店")
        self.assertEqual(result["store_name_candidates"], ["ケーズデンキ山口店"])

    def test_unquoted_school_branch_name_is_extracted_from_title(self):
        result = module.extract_explicit_store_identity(
            "【下関市】LUNA STUDIO シーモール下関校が11月21日にオープン",
            "",
        )
        self.assertEqual(result["store_name"], "LUNA STUDIO シーモール下関校")

    def test_unquoted_title_with_two_store_names_is_not_guessed(self):
        result = module.extract_explicit_store_identity(
            "【防府市】カプセルトイ専門店とクレーンゲーム専門店が12月16日オープン",
            "2店舗がオープンします。",
        )
        self.assertEqual(result["store_name"], "")

    def test_multiple_store_names_are_not_selected(self):
        result = module.extract_explicit_store_identity(
            "「青空カフェ」と「緑屋」が同時オープン",
            "青空カフェと緑屋が山口県山口市中央1-2-3にオープンします。",
        )
        self.assertEqual(result["store_name"], "")
        self.assertNotEqual(result["store_name_extraction_status"], "単一候補")

    def test_city_name_without_street_address_is_not_address(self):
        result = module.extract_explicit_store_identity(
            "山口市に新店オープン",
            "新しいカフェが山口県山口市にオープンします。",
        )
        self.assertEqual(result["address"], "")
        self.assertEqual(result["address_extraction_status"], "候補なし")

    def test_ambiguous_addresses_are_not_selected(self):
        result = module.extract_explicit_store_identity(
            "新店オープン",
            "店舗Aは山口県山口市中央1-2-3、店舗Bは山口県宇部市南4-5-6です。",
        )
        self.assertEqual(result["address"], "")
        self.assertEqual(result["address_extraction_status"], "複数候補・要確認")


    def test_official_shop_listing_extracts_quoted_name_address_and_planned_status(self):
        body = (
            "店名「モビスク」は2026年12月18日にオープン予定です。"
            "施設所在地（公式アクセス情報）: 山口県下関市竹崎町4-4-8"
        )
        result = module.extract_explicit_store_identity(
            "モビスク（シーモール下関）2026年12月18日オープン",
            body,
        )
        self.assertEqual(result["store_name"], "モビスク")
        self.assertEqual(result["store_name_extraction_status"], "単一候補")
        self.assertEqual(result["address"], "山口県下関市竹崎町4-4-8")
        self.assertEqual(result["municipality"], "下関市")
        self.assertEqual(result["opening_status_evidence"], "予定表現あり")

    def test_official_listing_structured_fields_survive_candidate_conversion(self):
        today = module.now_jst().date()
        body = (
            "店名「LUNA STUDIO」は2026年11月21日にオープンしました。"
            "施設名: シーモール下関。業種: キッズスクール。場所: 5階。"
            "施設所在地（公式アクセス情報）: 山口県下関市竹崎町4-4-8"
        )
        item = {
            "title": "新店オープン：LUNA STUDIO（シーモール下関）",
            "url": "https://www.seamall.jp/info/new-shop/",
            "source_name": "シーモール下関公式・新店情報",
            "category": ["新店・開店"],
            "published_date": "",
            "event_date": "2026-11-21",
            "body_excerpt": body,
            "source_record_type": "official_shop_listing",
            "source_checked_at": today.isoformat(),
            "store_name": "LUNA STUDIO",
            "facility_name": "シーモール下関",
            "industry": "キッズスクール",
            "floor": "5階",
            "facility_address": "山口県下関市竹崎町4-4-8",
            "opening_date": "2026年11月21日",
            "area": ["下関市"],
        }
        candidate = module.convert_candidate(item, "公式サイト", 1)
        self.assertIsNotNone(candidate)
        draft = module.make_draft(candidate)
        self.assertEqual(draft["store_name"], "LUNA STUDIO")
        self.assertEqual(draft["store_name_candidates"], ["LUNA STUDIO"])
        self.assertIn("LUNA STUDIO", draft["identity_evidence_text"])
        self.assertEqual(draft["address"], "山口県下関市竹崎町4-4-8")
        self.assertEqual(draft["address_candidates"], ["山口県下関市竹崎町4-4-8"])
        self.assertEqual(draft["municipality"], "下関市")
        self.assertEqual(draft["facility_name"], "シーモール下関")
        self.assertEqual(draft["industry"], "キッズスクール")
        self.assertEqual(draft["floor"], "5階")
        self.assertEqual(draft["opening_status_evidence"], "実施済み表現あり")

    def test_official_structured_address_is_used_when_body_omits_it(self):
        today = module.now_jst().date()
        item = {
            "title": "「青空カフェ」が12月1日オープン予定",
            "url": "https://example.com/tenant-list",
            "source_name": "商業施設公式",
            "category": ["新店・開店"],
            "published_date": "",
            "event_date": (today + module.timedelta(days=5)).isoformat(),
            "body_excerpt": "店名「青空カフェ」は12月1日にオープン予定です。施設名: 公式施設。",
            "source_record_type": "official_shop_listing",
            "source_checked_at": today.isoformat(),
            "store_name": "青空カフェ",
            "facility_name": "公式施設",
            "facility_address": "山口県山口市中央1-2-3",
            "area": ["山口市"],
        }
        draft = module.make_draft(module.convert_candidate(item, "公式サイト", 1))
        self.assertEqual(draft["address"], "山口県山口市中央1-2-3")
        self.assertEqual(draft["address_candidates"], ["山口県山口市中央1-2-3"])
        self.assertEqual(draft["municipality"], "山口市")

    def test_official_listing_uses_exact_structured_opening_date(self):
        today = module.now_jst().date()
        item = {
            "title": "LUNA STUDIO（シーモール下関）2026年11月21日オープン",
            "url": "https://www.seamall.jp/info/new-shop/",
            "source_name": "シーモール下関公式・新店情報",
            "category": ["新店・開店"],
            "published_date": "",
            "body_excerpt": (
                "店名「LUNA STUDIO」はオープンしました。"
                "施設所在地（公式アクセス情報）: 山口県下関市竹崎町4-4-8"
            ),
            "source_record_type": "official_shop_listing",
            "source_checked_at": today.isoformat(),
            "store_name": "LUNA STUDIO",
            "opening_date": "2026年11月21日",
            "facility_name": "シーモール下関",
            "facility_address": "山口県下関市竹崎町4-4-8",
            "area": ["下関市"],
        }
        candidate = module.convert_candidate(item, "公式サイト", 1)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate["event_date"], "2026-11-21")

    def test_invalid_structured_opening_date_is_not_accepted(self):
        self.assertEqual(module.parse_official_opening_date("2026年2月30日"), "")
        self.assertEqual(module.parse_official_opening_date("11月21日"), "")

    def test_two_digit_year_official_opening_date_is_parsed(self):
        self.assertEqual(module.parse_official_opening_date("27年1月14日"), "2027-01-14")
        self.assertEqual(module.parse_official_opening_date("26年11月3日"), "2026-11-03")

    def test_izumi_official_shop_domain_is_classified_as_primary(self):
        result = module.classify_source_reliability(
            "ゆめタウン宇部公式・ショップ一覧",
            "https://www.izumi.jp/tenpo/ube/shop",
        )
        self.assertEqual(result["level"], "店舗・商業施設の公式情報")
        self.assertEqual(result["rank"], 3)


    def test_freshness_uses_publication_date_not_future_opening_date(self):
        today = module.now_jst().date()
        item = {
            "title": "「青空カフェ」が12月1日オープン予定",
            "url": "https://example.com/blue-cafe",
            "source_name": "店舗公式",
            "category": ["新店・開店"],
            "published_date": today.isoformat(),
            "event_date": (today + module.timedelta(days=7)).isoformat(),
            "body_excerpt": (
                "青空カフェは山口県山口市中央1-2-3に"
                "12月1日オープン予定です。"
            ),
        }
        draft = module.make_draft(item)
        self.assertEqual(draft["freshness"], "直近30日")
        self.assertEqual(draft["event_date"], item["event_date"])

    def test_quoted_store_name_with_soon_opening_keeps_full_name(self):
        result = module.extract_explicit_store_identity(
            "妻崎開作に「小哪吒麻辣湯 厚南店」が近日オープン。",
            "「小哪吒麻辣湯 厚南店」が近日オープンします。",
        )
        self.assertEqual(result["store_name"], "小哪吒麻辣湯 厚南店")
        self.assertEqual(result["store_name_extraction_status"], "単一候補")

    def test_title_municipality_beats_company_headquarters_in_body(self):
        result = module.extract_municipality_candidates(
            "【山口市】アルク平川店がリニューアルオープン",
            "丸久（山口県防府市、宇佐川社長）は12日、"
            "山口市平井のアルク平川店をリニューアルオープンしました。",
        )
        self.assertEqual(result, ["山口市"])

    def test_generic_opening_word_without_status_is_held(self):
        result = module.extract_explicit_store_identity(
            "新店オープン情報",
            "山口県山口市中央1-2-3に店舗がオープンするとの情報があります。",
        )
        self.assertEqual(result["opening_status_evidence"], "動作語のみ・状態不明")


    def test_official_listing_accepts_string_municipality_for_structured_identity(self):
        today = module.now_jst().date()
        item = {
            "title": "シーモール下関 新店オープン情報",
            "url": "https://www.seamall.jp/info/new-shop/",
            "source_name": "シーモール下関公式・新店情報",
            "category": ["新店・開店"],
            "published_date": "",
            "event_date": "2026-12-18",
            "body_excerpt": "2026年12月18日に新店舗がオープン予定です。",
            "source_record_type": "official_shop_listing",
            "source_checked_at": today.isoformat(),
            "store_name": "モビスク",
            "facility_name": "シーモール下関",
            "facility_address": "山口県下関市竹崎町4-4-8",
            "opening_date": "2026年12月18日",
            "area": "下関市",
        }
        draft = module.make_draft(item)
        self.assertEqual(draft["store_name"], "モビスク")
        self.assertEqual(draft["store_name_candidates"], ["モビスク"])
        self.assertEqual(draft["address"], "山口県下関市竹崎町4-4-8")
        self.assertEqual(draft["address_candidates"], ["山口県下関市竹崎町4-4-8"])
        self.assertEqual(draft["municipality"], "下関市")



if __name__ == "__main__":
    unittest.main()
