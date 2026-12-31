import unittest
from datetime import date

from scripts.national_publication_gate import annotate_corroboration, evaluate_publication_gate
from scripts.prefecture_engine import build_prefecture_config, engine_status

TODAY = date(2026, 12, 31)
MUNICIPALITIES = ["松江市", "出雲市"]


def official_cafe(**overrides):
    row = {
        "title": "カフェ「青空カフェ」が2027年1月10日にオープン",
        "url": "https://prtimes.jp/main/html/rd/p/000000001.html",
        "source_name": "PR TIMES 全国プレスリリース",
        "published_date": "2026-12-30",
        "body_excerpt": (
            "青空カフェは島根県松江市殿町1-1に2027年1月10日オープンします。"
            "カフェとして営業を開始します。"
        ),
        "categories": ["新店・開店"],
        "prefecture_id": "shimane",
        "prefecture_name": "島根県",
        "routing_confidence": "high",
        "store_event_eligibility": "eligible",
    }
    row.update(overrides)
    return row


class NationalPublicationGateTests(unittest.TestCase):
    def test_official_six_items_are_auto_publish_ready(self):
        result = evaluate_publication_gate(official_cafe(), MUNICIPALITIES, TODAY)
        self.assertEqual(result["publication_decision"], "auto_publish_ready")
        self.assertTrue(all(result["six_item_checks"].values()))
        self.assertEqual(result["industry"], "カフェ")
        self.assertEqual(result["six_item_values"]["municipality"], "松江市")
        self.assertEqual(result["six_item_values"]["business_status"], "開店予定")

    def test_regional_media_needs_approval_even_with_six_items(self):
        result = evaluate_publication_gate(
            official_cafe(url="https://example-media.jp/news/1"), MUNICIPALITIES, TODAY
        )
        self.assertEqual(result["publication_decision"], "needs_approval")
        self.assertIn("official_source_not_verified", result["publication_gate_reasons"])

    def test_ambiguous_date_needs_approval(self):
        result = evaluate_publication_gate(
            official_cafe(
                title="カフェ「青空カフェ」が1月中旬にオープン",
                body_excerpt="青空カフェは島根県松江市殿町1-1に1月中旬オープンします。",
            ),
            MUNICIPALITIES, TODAY,
        )
        self.assertEqual(result["publication_decision"], "needs_approval")
        self.assertFalse(result["six_item_checks"]["event_date"])

    def test_unclassified_candidate_is_held(self):
        result = evaluate_publication_gate(
            official_cafe(prefecture_id="", prefecture_name="",
                          routing_confidence="unclassified"),
            MUNICIPALITIES, TODAY,
        )
        self.assertEqual(result["publication_decision"], "hold")

    def test_google_news_wrapper_is_not_a_source(self):
        result = evaluate_publication_gate(
            official_cafe(url="https://news.google.com/rss/articles/example"),
            MUNICIPALITIES, TODAY,
        )
        self.assertFalse(result["six_item_checks"]["source_url"])
        self.assertEqual(result["publication_decision"], "needs_approval")


class OfficialLinkCandidateTests(unittest.TestCase):
    def test_media_article_links_become_candidates_not_proof(self):
        candidate = official_cafe(
            url="https://example-media.jp/news/1",
            body_excerpt=(
                "青空カフェは島根県松江市中心商店街1-1に2027年1月10日オープンします。"
                "公式Instagram https://www.instagram.com/aozora_cafe/ "
                "公式サイト https://aozora-cafe.example.jp/ "
                "出典 https://example-media.jp/news/1"
            ),
        )
        result = evaluate_publication_gate(candidate, MUNICIPALITIES, TODAY)
        self.assertEqual(result["publication_decision"], "needs_approval")
        kinds = [row["kind"] for row in result["official_link_candidates"]]
        self.assertIn("公式SNS候補（Instagram）", kinds)
        self.assertIn("店舗・企業公式サイト候補", kinds)
        hosts = [row["host"] for row in result["official_link_candidates"]]
        self.assertNotIn("example-media.jp", hosts)


class CorroborationTests(unittest.TestCase):
    def test_media_copy_of_official_ready_record_is_flagged(self):
        official = evaluate_publication_gate(official_cafe(), MUNICIPALITIES, TODAY)
        official.update(official_cafe())
        media_candidate = official_cafe(url="https://example-media.jp/news/1")
        media = evaluate_publication_gate(media_candidate, MUNICIPALITIES, TODAY)
        media.update(media_candidate)
        rows = annotate_corroboration([official, media])
        self.assertFalse(rows[0].get("corroborated_duplicate", False))
        self.assertTrue(rows[1]["corroborated_duplicate"])
        self.assertEqual(rows[1]["publication_decision"], "needs_approval")


class ExtractionImprovementTests(unittest.TestCase):
    def test_municipality_without_prefecture_prefix(self):
        candidate = official_cafe(body_excerpt=(
            "青空カフェは松江市殿町1-1に2027年1月10日オープンします。"
            "カフェとして営業を開始します。"))
        result = evaluate_publication_gate(candidate, MUNICIPALITIES, TODAY)
        self.assertEqual(result["six_item_values"]["municipality"], "松江市")
        self.assertEqual(result["publication_decision"], "auto_publish_ready")

    def test_slash_event_date(self):
        candidate = official_cafe(
            title="青空カフェ 2027/1/10 オープン",
            body_excerpt="青空カフェは松江市に2027/1/10オープンします。営業を開始します。")
        result = evaluate_publication_gate(candidate, MUNICIPALITIES, TODAY)
        self.assertEqual(result["six_item_values"]["event_date"], "2027-01-10")


class PrefectureEngineTests(unittest.TestCase):
    def test_any_prefecture_builds_review_only_config(self):
        config = build_prefecture_config(
            {"id": "fukuoka", "name": "福岡県", "code": "40"}
        )
        self.assertTrue(config["review_only_mode"])
        self.assertFalse(config["publication_enabled"])
        self.assertEqual(config["public_path"], "fukuoka")
        self.assertIn("福岡市", config["municipalities"])

    def test_engine_covers_all_47_prefectures(self):
        status = engine_status()
        self.assertEqual(status["prefecture_count"], 47)
        self.assertGreaterEqual(status["configured_count"], 3)
        yamaguchi = next(
            row for row in status["prefectures"] if row["prefecture_id"] == "yamaguchi"
        )
        self.assertTrue(yamaguchi["ready_for_publication"])


if __name__ == "__main__":
    unittest.main()
