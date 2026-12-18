import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import private_review_sync as sync


class PrivateReviewPrefecturePathTests(unittest.TestCase):
    def test_yamaguchi_keeps_existing_private_review_paths(self):
        paths = sync.prefecture_paths({"id": "yamaguchi"})
        self.assertEqual(paths["drafts"], ("data/drafts.json", "incoming/drafts.json"))
        self.assertEqual(paths["approvals_remote"], "data/publication_approvals.json")

    def test_shimane_uses_separate_private_review_paths(self):
        paths = sync.prefecture_paths({"id": "shimane"})
        self.assertEqual(paths["drafts"], ("data/regions/shimane/drafts.json", "incoming/shimane/drafts.json"))
        self.assertEqual(paths["approvals_remote"], "data/shimane/publication_approvals.json")

    def test_shimane_private_review_upload_is_allowed_but_publication_is_disabled(self):
        from prefecture_config import load_config
        shimane = load_config()["prefectures"]["shimane"]
        self.assertTrue(shimane["enabled"])
        self.assertTrue(shimane["collection_enabled"])
        self.assertTrue(shimane["review_only_mode"])
        self.assertFalse(shimane["publication_enabled"])
        self.assertFalse(shimane["auto_opening"]["enabled"])
        self.assertTrue(all(not source.get("enabled", False) for source in shimane["sources"]))
        self.assertTrue(any(source.get("review_only_enabled", False) for source in shimane["sources"]))


if __name__ == "__main__":
    unittest.main()
