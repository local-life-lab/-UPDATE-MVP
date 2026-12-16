import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "collection_report.py"
spec = importlib.util.spec_from_file_location("collection_report", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class CollectionReportTests(unittest.TestCase):
    def test_counts_sources_candidates_and_review_only(self):
        report = module.build_report(
            {"sources": [
                {"name": "県", "status": "reachable", "fetch_errors": []},
                {"name": "市", "status": "partial", "fetch_errors": [{"url": "x"}]},
            ], "candidates": [{"id": "a"}]},
            {"sources": [{"name": "RSS", "items_read": 4}], "candidates": [{"id": "b"}]},
            {"drafts": [
                {"id": "a", "status": "未確認・公開禁止", "review_flags": ["公開日未確認"]},
                {"id": "b", "status": "未確認・公開禁止", "review_flags": []},
            ]},
        )
        self.assertEqual(report["official_reachable"], 1)
        self.assertEqual(report["official_partial"], 1)
        self.assertEqual(report["official_candidates"], 1)
        self.assertEqual(report["rss_items_read"], 4)
        self.assertEqual(report["draft_count"], 2)
        self.assertEqual(report["flagged_drafts"], 1)
        self.assertEqual(report["review_only_drafts"], 2)
        self.assertEqual(report["unsafe_drafts"], 0)

    def test_report_breaks_down_drafts_for_review_prioritization(self):
        report = module.build_report(
            {"sources": [], "candidates": []},
            {"sources": [], "candidates": []},
            {"drafts": [
                {"status": "未確認・公開禁止", "category": ["新店・開店", "閉店"],
                 "municipality_group": "山口市", "freshness": "直近30日",
                 "review_bucket": "通常候補（要確認）", "content_type": "飲食店"},
                {"status": "未確認・公開禁止", "category": ["新店・開店"],
                 "municipality_group": "下関市", "freshness": "日付確認が必要",
                 "review_bucket": "確認待ち", "content_type": "小売店"},
            ]},
        )
        self.assertEqual(report["category_counts"], {"新店・開店": 2, "閉店": 1})
        self.assertEqual(report["municipality_counts"], {"下関市": 1, "山口市": 1})
        self.assertEqual(report["freshness_counts"], {"日付確認が必要": 1, "直近30日": 1})
        self.assertEqual(report["review_bucket_counts"], {"確認待ち": 1, "通常候補（要確認）": 1})
        self.assertEqual(report["content_type_counts"], {"小売店": 1, "飲食店": 1})
        rendered = module.render_markdown(report)
        self.assertIn("市町別の審査候補", rendered)
        self.assertIn("山口市: 1件", rendered)
        self.assertIn("確認待ち: 1件", rendered)

    def test_review_flags_are_counted_by_type(self):
        report = module.build_report(
            {"sources": [], "candidates": []},
            {"sources": [], "candidates": []},
            {"drafts": [
                {"status": "未確認・公開禁止",
                 "review_flags": ["公開日未確認", "市町未特定"]},
                {"status": "未確認・公開禁止",
                 "review_flags": ["公開日未確認"]},
                {"status": "未確認・公開禁止", "review_flags": []},
            ]},
        )
        self.assertEqual(
            report["review_flag_counts"],
            {"公開日未確認": 2, "市町未特定": 1},
        )
        rendered = module.render_markdown(report)
        self.assertIn("確認事項・不足情報の内訳", rendered)
        self.assertIn("公開日未確認: 2件", rendered)

    def test_excluded_candidate_reason_counts_are_reported(self):
        report = module.build_report(
            {"sources": [], "candidates": []},
            {"sources": [], "candidates": []},
            {"drafts": []},
            {"excluded_count": 2, "reason_counts": {"イベント・催事": 1, "店舗動作の根拠不足（要再確認）": 1}, "candidates": []},
        )
        self.assertEqual(report["excluded_audit_count"], 2)
        self.assertEqual(report["excluded_reason_counts"]["イベント・催事"], 1)
        self.assertIn("除外理由の内訳", module.render_markdown(report))

    def test_rss_quality_metrics_report_date_body_and_limit_by_source(self):
        metrics = module.build_rss_quality_metrics(
            [{"name": "媒体A", "items_read": 3}, {"name": "媒体B", "items_read": 1}],
            [
                {"source_name": "媒体A", "published_date": "2026-11-18", "body_excerpt": "本文", "body_excerpt_method": "article_meta_or_paragraph", "article_fetch_status": "success"},
                {"source_name": "媒体A", "published_date": "", "body_excerpt": "概要", "body_excerpt_method": "RSS description", "article_fetch_status": "not_requested"},
                {"source_name": "媒体A", "published_date": "", "body_excerpt": "", "body_excerpt_method": "not_fetched_limit", "article_fetch_status": "not_requested"},
                {"source_name": "媒体B", "published_date": "2026-11-18", "body_excerpt": "", "body_excerpt_method": "fetch_failed", "article_fetch_status": "http_403"},
            ],
        )
        self.assertEqual(metrics["candidate_count"], 4)
        self.assertEqual(metrics["dated_count"], 2)
        self.assertEqual(metrics["date_missing_count"], 2)
        self.assertEqual(metrics["excerpt_count"], 2)
        self.assertEqual(metrics["not_fetched_limit"], 1)
        self.assertEqual(metrics["fetch_failed"], 1)
        self.assertEqual(metrics["sources"][0]["date_coverage_percent"], 33.3)
        self.assertEqual(metrics["sources"][0]["excerpt_coverage_percent"], 66.7)
        self.assertEqual(metrics["sources"][1]["fetch_failed"], 1)
        self.assertEqual(metrics["sources"][1]["article_http_status_counts"], {"http_403": 1})
        self.assertEqual(metrics["article_http_status_counts"], {"http_403": 1})

    def test_rss_quality_metrics_attribute_merged_candidate_to_each_source(self):
        metrics = module.build_rss_quality_metrics(
            [{"name": "媒体A", "items_read": 1}, {"name": "媒体B", "items_read": 1}],
            [{
                "source_name": "媒体A", "source_names": ["媒体A", "媒体B"],
                "published_date": "2026-11-19", "body_excerpt": "本文",
                "body_excerpt_method": "article_meta_or_paragraph",
                "article_fetch_status": "success",
            }],
        )
        self.assertEqual(metrics["candidate_count"], 1)
        self.assertEqual(metrics["sources"][0]["candidate_count"], 1)
        self.assertEqual(metrics["sources"][1]["candidate_count"], 1)
        self.assertEqual(metrics["sources"][0]["excerpt_coverage_percent"], 100.0)
        self.assertEqual(metrics["sources"][1]["excerpt_coverage_percent"], 100.0)

    def test_non_review_only_draft_is_detected(self):
        report = module.build_report(
            {"sources": [], "candidates": []},
            {"sources": [], "candidates": []},
            {"drafts": [{"id": "unsafe", "status": "公開"}]},
        )
        self.assertEqual(report["unsafe_drafts"], 1)

    def test_report_discloses_source_issues(self):
        report = module.build_report(
            {"sources": [{"name": "県公式", "status": "check_needed", "fetch_errors": []}], "candidates": []},
            {"sources": [], "candidates": []},
            {"drafts": []},
        )
        rendered = module.render_markdown(report)
        self.assertIn("県公式", rendered)
        self.assertIn("check_needed", rendered)

    def test_duplicate_candidates_are_reported_without_removal(self):
        duplicates = module.audit_duplicates(
            [{"title": "新店オープンのお知らせ", "url": "https://example.jp/news/1?utm_source=x", "area": "山口市"}],
            [{"title": "新店オープンのお知らせ", "url": "https://example.jp/news/1", "area": "山口市"}],
        )
        self.assertGreaterEqual(len(duplicates), 1)
        self.assertEqual(len(duplicates[0]["entries"]), 2)

    def test_stale_collection_timestamp_is_detected(self):
        old = module.parse_collection_time("2020-01-01T00:00:00Z")
        age_hours = (module.datetime.now(module.timezone.utc) - old).total_seconds() / 3600
        self.assertGreater(age_hours, 8)

    def test_rss_http_error_is_reported(self):
        report = module.build_report(
            {"sources": [], "candidates": []},
            {"sources": [{"name": "RSS", "items_read": 0, "diagnostics": {"http_status": 503}}], "candidates": []},
            {"drafts": []},
        )
        self.assertEqual(report["rss_issues"][0]["http_status"], 503)

if __name__ == "__main__":
    unittest.main()
