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

    def test_shimane_candidate_upload_is_not_enabled_in_config(self):
        from prefecture_config import load_config
        shimane = load_config()["prefectures"]["shimane"]
        self.assertFalse(shimane["enabled"])
        self.assertFalse(shimane["collection_enabled"])
        self.assertFalse(shimane["publication_enabled"])


if __name__ == "__main__":
    unittest.main()
