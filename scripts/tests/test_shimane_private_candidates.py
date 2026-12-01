import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build_shimane_private_candidates as builder


class ShimanePrivateCandidateExportTests(unittest.TestCase):
    def sample_report(self):
        return {
            "generated_at": "2026-12-01T00:00:00+00:00",
            "prefecture": "島根県",
            "mode": "read_only_source_audit",
            "publication_enabled": False,
            "sources": [{
                "source_id": "official",
                "source_name": "公式情報",
                "source_url": "https://official.example/news",
                "candidates": [
                    {
                        "title": "新店Aオープン",
                        "url": "https://official.example/a",
                        "published_date": "2026-12-01",
                        "body_excerpt": "本文の根拠",
                        "source_name": "公式情報",
                        "source_url": "https://official.example/news",
                        "appraisal": {
                            "decision": "査定通過・人手確認必須",
                            "category": "新店・開店",
                            "municipality": "松江市",
                            "municipality_basis": "本文住所",
                            "event_date": "2026-12-10",
                            "reasons": [],
                        },
                    },
                    {
                        "title": "候補B",
                        "url": "https://official.example/b",
                        "appraisal": {"decision": "保留", "reasons": ["所在地未確認"]},
                    },
                    {
                        "title": "除外C",
                        "url": "https://official.example/c",
                        "appraisal": {"decision": "除外", "reasons": ["イベント"]},
                    },
                ],
            }],
        }

    def test_exports_only_passed_and_held_candidates_as_unapproved(self):
        store = builder.build_candidate_store(self.sample_report())
        self.assertEqual(store["candidate_count"], 2)
        self.assertEqual(
            {item["decision"] for item in store["candidates"]},
            {"査定通過・人手確認必須", "保留"},
        )
        for item in store["candidates"]:
            self.assertEqual(item["review_status"], "未確認・公開禁止")
            self.assertTrue(item["approval_required"])
            self.assertFalse(item["publication_allowed"])
        self.assertFalse(store["publication_enabled"])
        self.assertFalse(store["collection_enabled"])

    def test_candidate_id_is_stable_and_duplicate_urls_are_deduplicated(self):
        report = self.sample_report()
        duplicate = dict(report["sources"][0]["candidates"][0])
        duplicate["source_name"] = "別の公式一覧"
        report["sources"].append({
            "source_id": "second",
            "source_name": "別情報源",
            "source_url": "https://official.example/other",
            "candidates": [duplicate],
        })
        store = builder.build_candidate_store(report)
        self.assertEqual(store["candidate_count"], 2)
        row = next(item for item in store["candidates"] if item["url"].endswith("/a"))
        self.assertEqual(row["candidate_id"], builder.stable_candidate_id("https://official.example/a"))

    def test_rejects_non_shimane_or_non_read_only_reports(self):
        report = self.sample_report()
        report["prefecture"] = "山口県"
        with self.assertRaises(ValueError):
            builder.build_candidate_store(report)
        report = self.sample_report()
        report["publication_enabled"] = True
        with self.assertRaises(ValueError):
            builder.build_candidate_store(report)

    def test_ignores_non_https_candidate_urls(self):
        report = self.sample_report()
        report["sources"][0]["candidates"][0]["url"] = "http://official.example/a"
        store = builder.build_candidate_store(report)
        self.assertEqual(store["candidate_count"], 1)


if __name__ == "__main__":
    unittest.main()
