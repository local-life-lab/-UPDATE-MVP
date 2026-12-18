"""End-to-end safety contract for prefecture-scoped publication."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = json.loads((ROOT / "data" / "prefecture_config.json").read_text(encoding="utf-8"))
WORKFLOW = (ROOT / ".github" / "workflows" / "publish-approved.yml").read_text(encoding="utf-8")
SYNC = (ROOT / "scripts" / "private_review_sync.py").read_text(encoding="utf-8")


class PrefecturePublicationPipelineTests(unittest.TestCase):
    def test_yamaguchi_remains_default_and_legacy_root(self):
        self.assertEqual(CONFIG["default_prefecture"], "yamaguchi")
        yamaguchi = CONFIG["prefectures"]["yamaguchi"]
        self.assertTrue(yamaguchi["enabled"])
        self.assertTrue(yamaguchi["collection_enabled"])
        self.assertTrue(yamaguchi["publication_enabled"])
        self.assertEqual(yamaguchi["public_path"], "")
        self.assertEqual(yamaguchi["base_url"], "https://local-life-lab.github.io/-UPDATE-MVP/")

    def test_shimane_is_review_only_and_publication_isolated(self):
        shimane = CONFIG["prefectures"]["shimane"]
        self.assertTrue(shimane["enabled"])
        self.assertTrue(shimane["collection_enabled"])
        self.assertTrue(shimane["review_only_mode"])
        self.assertFalse(shimane["publication_enabled"])
        self.assertFalse(shimane["auto_opening"]["enabled"])
        self.assertEqual(
            shimane["auto_opening"]["allowed_domains"],
            ["wjrsd.co.jp", "shamine.jp", "izumi.co.jp", "izumi.jp"],
        )
        self.assertFalse(shimane["publication_enabled"])
        self.assertEqual(shimane["public_path"], "shimane")
        self.assertEqual(shimane["private_review_repo"], "local-life-lab/shimane-private-candidates")
        self.assertNotEqual(
            shimane["private_review_repo"],
            CONFIG["prefectures"]["yamaguchi"].get("private_review_repo", "local-life-lab/yamaguchi-review-private"),
        )
        self.assertTrue(all(not source.get("enabled", False) for source in shimane.get("sources", [])))

    def test_workflow_defaults_scheduled_publication_to_yamaguchi(self):
        self.assertIn('default: yamaguchi', WORKFLOW)
        self.assertIn("inputs.prefecture_id || 'yamaguchi'", WORKFLOW)
        self.assertIn('cron: "13,43 * * * *"', WORKFLOW)

    def test_manual_workflow_runs_gate_before_private_download_and_publication(self):
        gate = WORKFLOW.index("get_publication_prefecture()")
        download = WORKFLOW.index("run: python scripts/private_review_sync.py download")
        publish = WORKFLOW.index("run: python scripts/publish_approved.py")
        auto_publish = WORKFLOW.index("run: python scripts/auto_publish_openings.py")
        seo = WORKFLOW.index("run: python scripts/build_seo_pages.py")
        self.assertLess(gate, download)
        self.assertLess(download, publish)
        self.assertLess(publish, auto_publish)
        self.assertLess(auto_publish, seo)

    def test_private_review_repository_is_selected_from_prefecture_config(self):
        self.assertIn('prefecture.get("private_review_repo")', SYNC)
        self.assertIn('PRIVATE_REPO = str(prefecture.get("private_review_repo")', SYNC)

    def test_public_commit_targets_are_scoped_by_prefecture(self):
        self.assertIn('if prefecture_id == config["default_prefecture"]:', WORKFLOW)
        self.assertIn('f"{public_path}/"', WORKFLOW)
        self.assertIn('f"data/regions/{prefecture_id}/published.json"', WORKFLOW)
        self.assertIn('["git", "add", "--", *targets]', WORKFLOW)
        self.assertNotIn('git add -A', WORKFLOW)

    def test_published_records_are_scoped_by_explicit_prefecture_id(self):
        from article_scope import normalize_article_prefecture
        yamaguchi = CONFIG["prefectures"]["yamaguchi"]
        shimane = CONFIG["prefectures"]["shimane"]
        explicit_shimane = {"id": "s1", "prefecture_id": "shimane"}
        explicit_yamaguchi = {"id": "y1", "prefecture_id": "yamaguchi"}
        legacy = {"id": "legacy"}
        self.assertIsNone(normalize_article_prefecture(explicit_shimane, yamaguchi, "yamaguchi"))
        self.assertIsNone(normalize_article_prefecture(explicit_yamaguchi, shimane, "yamaguchi"))
        self.assertEqual(
            normalize_article_prefecture(legacy, yamaguchi, "yamaguchi")["prefecture_id"],
            "yamaguchi",
        )
        self.assertIsNone(normalize_article_prefecture(legacy, shimane, "yamaguchi"))

    def test_published_records_receive_prefecture_id_before_output(self):
        from article_scope import normalize_article_prefecture
        article = {"id": "legacy", "title": "山口の旧記事"}
        normalized = normalize_article_prefecture(
            article, CONFIG["prefectures"]["yamaguchi"], "yamaguchi"
        )
        self.assertEqual(normalized["prefecture_id"], "yamaguchi")
        self.assertEqual(normalized["prefecture_name"], "山口県")


    def test_shimane_shamine_event_source_is_review_only_and_scoped(self):
        shimane = CONFIG["prefectures"]["shimane"]
        source = next(
            item for item in shimane["sources"]
            if item["id"] == "shamine_matsue_event_news"
        )
        self.assertEqual(source["domain"], "www.shamine.jp")
        self.assertEqual(source["authority"], "facility_first_party")
        self.assertEqual(source["usage"], "candidate_discovery")
        self.assertFalse(source["enabled"])
        self.assertTrue(source["audit_enabled"])
        self.assertTrue(source["review_only_enabled"])
        self.assertEqual(source["default_municipality"], "松江市")
        self.assertIn("ポップアップ", source["exclusions"])
        self.assertIn(
            "shamine_matsue_event_news",
            next(
                item for item in shimane["municipality_source_coverage"]
                if item["municipality"] == "松江市"
            )["source_ids"],
        )
        self.assertFalse(shimane["publication_enabled"])
        self.assertFalse(shimane["auto_opening"]["enabled"])


    def test_unnan_tanabe_operator_source_is_review_only_and_scoped(self):
        shimane = CONFIG["prefectures"]["shimane"]
        source = next(
            item for item in shimane["sources"]
            if item["id"] == "tanabe_tataranosato_news"
        )
        self.assertEqual(source["domain"], "tanabetataranosato.com")
        self.assertEqual(source["authority"], "operator_first_party")
        self.assertEqual(source["usage"], "candidate_discovery")
        self.assertFalse(source["enabled"])
        self.assertTrue(source["audit_enabled"])
        self.assertTrue(source["review_only_enabled"])
        self.assertEqual(source["location_aliases"]["道の駅たたらば壱番地"], "雲南市")
        self.assertIn("キッチンカー", source["exclusions"])
        self.assertIn(
            "tanabe_tataranosato_news",
            next(
                item for item in shimane["municipality_source_coverage"]
                if item["municipality"] == "雲南市"
            )["source_ids"],
        )
        self.assertFalse(shimane["publication_enabled"])
        self.assertFalse(shimane["auto_opening"]["enabled"])


if __name__ == "__main__":
    unittest.main()
