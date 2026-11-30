import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("audit_published_quality", ROOT / "audit_published_quality.py")
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class PublishedQualityAuditTests(unittest.TestCase):
    def test_matching_store_name_is_not_flagged(self):
        row = {
            "id": "a1",
            "title": "【山口市】テスト店がオープン",
            "store_name": "テスト店",
            "identity_evidence_text": "「テスト店」が山口市にオープンしました。",
            "source_url": "https://example.jp/news",
        }
        self.assertEqual(module.audit_article(row)["issues"], [])

    def test_store_name_missing_from_identity_evidence_is_flagged(self):
        row = {
            "id": "a2",
            "title": "【下関市】LUNA STUDIOがオープン",
            "store_name": "LUNA STUDIO",
            "identity_evidence_text": "モビスクがシーモール下関にオープン予定です。",
            "source_url": "https://example.jp/news",
        }
        self.assertIn("店舗名が保存済みの確認根拠文に見つからない", module.audit_article(row)["issues"])

    def test_missing_identity_evidence_is_flagged(self):
        row = {"id": "a5", "title": "記事", "store_name": "店舗", "source_url": "https://example.jp"}
        self.assertIn("店舗名の確認根拠文がない", module.audit_article(row)["issues"])

    def test_missing_source_is_flagged(self):
        row = {"id": "a3", "title": "記事", "store_name": "店舗"}
        self.assertIn("主出典URLがない、またはHTTP(S)ではない", module.audit_article(row)["issues"])

    def test_report_is_non_blocking_and_does_not_mutate_input(self):
        data = {"articles": [{
            "id": "a4", "title": "記事", "store_name": "A店",
            "identity_evidence_text": "B店の記事", "source_url": "https://example.jp",
        }]}
        before = repr(data)
        report = module.build_report(data)
        self.assertEqual(report["mode"], "report_only")
        self.assertEqual(report["flagged_article_count"], 1)
        self.assertEqual(repr(data), before)


if __name__ == "__main__":
    unittest.main()
