import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "shimane_auto_publish_readiness.py"
spec = importlib.util.spec_from_file_location("shimane_auto_publish_readiness", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ShimaneAutoPublicationReadinessTests(unittest.TestCase):
    def audit(self, candidate=None):
        candidate = candidate or {
            "title": "松江市の新店舗オープン",
            "url": "https://www.izumi.jp/news/open",
            "source_url": "https://www.izumi.jp/tenpo/izumo/news",
            "detail_status": "本文取得",
            "body_excerpt": "島根県松江市に新しい店舗がオープンします。" * 8,
            "status": "未確認・公開禁止",
            "appraisal": {
                "decision": "査定通過・人手確認必須",
                "municipality": "松江市",
                "event_date": "2026-12-10",
                "reasons": [],
            },
        }
        return {
            "prefecture": "島根県",
            "mode": "read_only_source_audit",
            "publication_enabled": False,
            "sources": [{"source_url": "https://www.izumi.jp/tenpo/izumo/news", "candidates": [candidate]}],
        }

    def test_even_passed_appraisal_remains_non_publishable_until_required_evidence_exists(self):
        report = module.build_report(self.audit(), ["izumi.jp"])
        self.assertEqual(report["automatic_publication_candidate_count"], 0)
        self.assertEqual(report["counts"]["自動公開不可"], 1)
        self.assertFalse(report["publication_enabled"])
        self.assertFalse(report["auto_publication_enabled"])
        self.assertTrue(report["approval_required"])
        self.assertIn("店舗名の一意抽出・独立店舗確認が未実装", report["blocker_counts"])

    def test_held_and_unfetched_candidates_are_blocked(self):
        candidate = {
            "title": "店舗ニュース",
            "url": "https://www.izumi.jp/news/a",
            "source_url": "https://www.izumi.jp/tenpo/izumo/news",
            "detail_status": "本文取得失敗",
            "status": "未確認・公開禁止",
            "appraisal": {"decision": "保留", "municipality": "", "event_date": ""},
        }
        report = module.build_report(self.audit(candidate), ["izumi.jp"])
        self.assertEqual(report["counts"]["保留"], 1)
        self.assertEqual(report["automatic_publication_candidate_count"], 0)
        self.assertIn("記事本文を正常取得できていない", report["blocker_counts"])

    def test_unapproved_domain_is_blocked(self):
        report = module.build_report(self.audit(), ["another.example"])
        self.assertIn("自動公開許可ドメインとして登録されていない", report["blocker_counts"])

    def test_rejects_non_shimane_or_publication_enabled_input(self):
        audit = self.audit()
        audit["prefecture"] = "山口県"
        with self.assertRaises(ValueError):
            module.build_report(audit, ["izumi.jp"])
        audit = self.audit()
        audit["publication_enabled"] = True
        with self.assertRaises(ValueError):
            module.build_report(audit, ["izumi.jp"])


if __name__ == "__main__":
    unittest.main()
