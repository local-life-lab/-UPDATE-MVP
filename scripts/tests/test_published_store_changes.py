import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "track_published_changes.py"
spec = importlib.util.spec_from_file_location("track_published_changes", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PublishedStoreChangeTests(unittest.TestCase):
    def published(self, town="宇部市", title="カフェ青空店がオープン", status="営業中"):
        return {
            "id": "published-1", "title": title,
            "body": "宇部市のカフェ青空店。", "municipality": town,
            "business_status": status, "category": ["新店・開店"],
            "source_url": "https://example.jp/old",
        }

    def candidate(self, town="宇部市", title="カフェ青空店が閉店", category=None, status="未確認・公開禁止"):
        return {
            "id": "draft-1", "title": title,
            "body_excerpt": "宇部市のカフェ青空店が閉店する。",
            "municipality": town, "category": category or ["閉店"],
            "source_url": "https://example.jp/new", "status": status,
        }

    def test_flags_closure_for_published_store_and_marks_review_candidate(self):
        draft = self.candidate()
        alerts = module.find_status_changes([draft], [self.published()])
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["candidate_status"], "閉店")
        self.assertTrue(draft["published_change_candidates"][0]["review_required"])
        self.assertEqual(draft["published_change_candidates"][0]["published_title"], "カフェ青空店がオープン")
        self.assertEqual(draft["published_change_candidates"][0]["published_source_url"], "https://example.jp/old")

    def test_does_not_match_different_municipality(self):
        self.assertEqual(
            module.find_status_changes([self.candidate("下関市")], [self.published()]), []
        )

    def test_does_not_match_different_store(self):
        draft = self.candidate(title="カフェ木漏れ日店が閉店")
        draft["body_excerpt"] = "宇部市のカフェ木漏れ日店が閉店する。"
        self.assertEqual(module.find_status_changes([draft], [self.published()]), [])

    def test_does_not_alert_same_category_coverage(self):
        draft = self.candidate(category=["新店・開店"])
        self.assertEqual(module.find_status_changes([draft], [self.published()]), [])

    def test_does_not_alert_same_source_url(self):
        draft = self.candidate()
        draft["source_url"] = "https://example.jp/old?utm_source=rss"
        self.assertEqual(module.find_status_changes([draft], [self.published()]), [])

    def test_ignores_candidates_that_are_not_review_only(self):
        draft = self.candidate(status="公開済み")
        self.assertEqual(module.find_status_changes([draft], [self.published()]), [])

    def test_review_metadata_includes_safe_published_source_fields(self):
        draft = self.candidate()
        module.find_status_changes([draft], [self.published()])
        change = draft["published_change_candidates"][0]
        self.assertTrue(change["published_source_url"].startswith("https://"))
        self.assertTrue(change["published_title"])

    def test_supports_legacy_string_categories(self):
        draft = self.candidate(category="閉店")
        published = self.published()
        published["category"] = "新店・開店"
        self.assertEqual(
            len(module.find_status_changes([draft], [published])), 1
        )

    def test_supports_plain_string_source_urls_and_keeps_primary_source(self):
        article = {
            "source_urls": ["https://example.jp/secondary"],
            "source_url": "https://example.jp/primary?utm_source=feed",
        }
        records = module.source_records(article)
        self.assertEqual(
            [item["url"] for item in records],
            ["https://example.jp/secondary"],
        )

    def test_uses_primary_source_as_fallback_when_source_list_is_empty(self):
        records = module.source_records({
            "source_urls": [],
            "source_url": "https://example.jp/primary?utm_source=feed",
        })
        self.assertEqual(
            [item["url"] for item in records],
            ["https://example.jp/primary"],
        )

    def test_rejects_credentials_in_source_urls(self):
        article = {"source_url": "https://user:pass@example.jp/private"}
        self.assertEqual(module.source_records(article), [])

    def test_report_explicitly_says_manual_review_only(self):
        report = module.render_markdown([])
        self.assertIn("自動承認・公開記事の自動変更を行いません", report)


if __name__ == "__main__":
    unittest.main()
