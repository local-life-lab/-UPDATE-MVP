import importlib.util
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SCRIPT = ROOT / "generate_drafts.py"
spec = importlib.util.spec_from_file_location("generate_drafts_prefecture_tests", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PrefectureDraftGenerationTests(unittest.TestCase):
    def setUp(self):
        self.shimane = {
            "id": "shimane", "name": "島根県",
            "municipalities": [
                "松江市", "浜田市", "出雲市", "益田市", "大田市", "安来市",
                "江津市", "雲南市", "奥出雲町", "飯南町", "川本町", "美郷町",
                "邑南町", "津和野町", "吉賀町", "海士町", "西ノ島町",
                "知夫村", "隠岐の島町",
            ],
        }

    def test_shimane_municipality_is_extracted_from_explicit_address(self):
        self.assertEqual(
            module.extract_municipality_candidates(
                "新しいカフェがオープン",
                "島根県松江市朝日町1-1に新店舗がオープンしました。",
                prefecture=self.shimane,
            ),
            ["松江市"],
        )

    def test_other_prefecture_municipality_is_not_mixed_into_shimane(self):
        self.assertEqual(
            module.extract_municipality_candidates(
                "新しいカフェがオープン",
                "鳥取県米子市に新店舗がオープンしました。",
                prefecture=self.shimane,
            ),
            [],
        )

    def test_shimane_store_identity_uses_prefecture_name_and_municipalities(self):
        identity = module.extract_explicit_store_identity(
            "「青空カフェ」がオープン",
            "島根県松江市朝日町1-1に「青空カフェ」がオープンしました。",
            prefecture=self.shimane,
        )
        self.assertEqual(identity["municipality"], "松江市")
        self.assertEqual(identity["address"], "島根県松江市朝日町1-1")

    def test_make_draft_tags_prefecture_without_changing_review_only_status(self):
        draft = module.make_draft({
            "title": "松江市に「青空カフェ」がオープン",
            "url": "https://example.jp/news/1",
            "category": ["新店・開店"],
            "published_date": "2026-11-30",
            "event_date": "2026-12-04",
            "body_excerpt": "島根県松江市朝日町1-1に「青空カフェ」が2026年12月4日オープンします。",
            "area": ["松江市"],
        }, prefecture=self.shimane)
        self.assertEqual(draft["prefecture_id"], "shimane")
        self.assertEqual(draft["prefecture_name"], "島根県")
        self.assertEqual(draft["municipality"], "松江市")
        self.assertEqual(draft["status"], "未確認・公開禁止")

    def test_duplicate_store_entity_uses_selected_prefecture(self):
        self.assertIn(
            "青空カフェ",
            module.duplicate_store_entity(
                "「青空カフェ」がオープン（島根県松江市）",
                prefecture=self.shimane,
            ),
        )

    def test_exclusion_reason_does_not_treat_shimane_as_outside_yamaguchi(self):
        reason = module.exclusion_reason({
            "title": "松江市の青空カフェがオープン",
            "url": "https://example.jp/news/2",
            "body_excerpt": "島根県松江市朝日町1-1に開店しました。",
        }, prefecture=self.shimane)
        self.assertNotEqual(reason, "島根県外と確認")

    def test_default_yamaguchi_extraction_is_unchanged(self):
        self.assertEqual(
            module.extract_municipality_candidates(
                "山口市に新しい店舗がオープン",
                "山口県山口市黒川に店舗ができます。",
            ),
            ["山口市"],
        )


if __name__ == "__main__":
    unittest.main()
