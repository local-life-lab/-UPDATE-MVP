import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "collect_rss.py"
SPEC = importlib.util.spec_from_file_location("collect_rss", SCRIPT)
COLLECT_RSS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(COLLECT_RSS)


class HtmlSourcePathFilterTests(unittest.TestCase):
    def test_excludes_nested_tag_listing_path(self):
        self.assertTrue(COLLECT_RSS.is_non_article_listing_path("/articles/tag/s/open-close"))

    def test_keeps_individual_article_path(self):
        self.assertFalse(COLLECT_RSS.is_non_article_listing_path("/e-yama/articles/107679"))

    def test_excludes_category_and_pagination(self):
        for path in ("/category/yamaguchi", "/tag/open", "/page/2"):
            with self.subTest(path=path):
                self.assertTrue(COLLECT_RSS.is_non_article_listing_path(path))

    def test_keeps_nested_article_path_without_taxonomy_segments(self):
        self.assertFalse(COLLECT_RSS.is_non_article_listing_path("/articles/2026/12/store-opening"))


if __name__ == "__main__":
    unittest.main()
