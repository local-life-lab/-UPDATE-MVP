import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from article_scope import article_matches_prefecture, normalize_article_prefecture


class ArticleScopeTests(unittest.TestCase):
    def setUp(self):
        self.yamaguchi = {"id": "yamaguchi", "name": "山口県"}
        self.shimane = {"id": "shimane", "name": "島根県"}

    def test_explicit_matching_prefecture_is_accepted(self):
        self.assertTrue(article_matches_prefecture(
            {"prefecture_id": "shimane"}, "shimane", "yamaguchi"
        ))

    def test_explicit_other_prefecture_is_rejected(self):
        self.assertFalse(article_matches_prefecture(
            {"prefecture_id": "shimane"}, "yamaguchi", "yamaguchi", True
        ))

    def test_legacy_record_is_only_accepted_for_default_prefecture(self):
        article = {"municipality": "宇部市"}
        self.assertTrue(article_matches_prefecture(article, "yamaguchi", "yamaguchi", True))
        self.assertFalse(article_matches_prefecture(article, "shimane", "yamaguchi", True))
        self.assertFalse(article_matches_prefecture(article, "yamaguchi", "yamaguchi", False))

    def test_normalize_stamps_id_and_name_without_mutating_source(self):
        source = {"id": "a1", "title": "test"}
        normalized = normalize_article_prefecture(source, self.yamaguchi, "yamaguchi")
        self.assertEqual(normalized["prefecture_id"], "yamaguchi")
        self.assertEqual(normalized["prefecture_name"], "山口県")
        self.assertNotIn("prefecture_id", source)

    def test_non_default_record_requires_explicit_matching_id(self):
        self.assertIsNone(normalize_article_prefecture(
            {"id": "legacy"}, self.shimane, "yamaguchi"
        ))
        self.assertIsNone(normalize_article_prefecture(
            {"id": "wrong", "prefecture_id": "yamaguchi"}, self.shimane, "yamaguchi"
        ))
        self.assertEqual(
            normalize_article_prefecture(
                {"id": "right", "prefecture_id": "shimane"}, self.shimane, "yamaguchi"
            )["prefecture_id"],
            "shimane",
        )


if __name__ == "__main__":
    unittest.main()
