import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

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

    def test_html_source_records_success_status_and_date_counts(self):
        class Response:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return (
                    b'<a href="https://yama.minato-yamaguchi.co.jp/e-yama/articles/107679">'
                    b'2026/12/10 æ°åºãªã¼ãã³ã®ãç¥ãã</a>'
                )

        source = {
            "name": "山口新聞テスト",
            "url": "https://yama.minato-yamaguchi.co.jp/topics/shops/",
            "area": ["山口県内"],
        }
        with patch.object(COLLECT_RSS.urllib.request, "urlopen", return_value=Response()):
            items = COLLECT_RSS.fetch_html_source(source)

        self.assertEqual(len(items), 1)
        self.assertEqual(source["_diagnostics"]["http_status"], 200)
        self.assertEqual(source["_diagnostics"]["dated_count"], 1)
        self.assertEqual(source["_diagnostics"]["undated_count"], 0)

    def test_html_source_distinguishes_http_403_and_404(self):
        for code in (403, 404):
            with self.subTest(code=code):
                source = {
                    "name": "HTTP test",
                    "url": "https://yama.minato-yamaguchi.co.jp/topics/shops/",
                    "area": ["山口県内"],
                }
                error = HTTPError(source["url"], code, "test", {}, None)
                with patch.object(COLLECT_RSS.urllib.request, "urlopen", side_effect=error):
                    self.assertEqual(COLLECT_RSS.fetch_html_source(source), [])
                self.assertEqual(source["_diagnostics"]["http_status"], code)
                self.assertIn(str(code), source["_diagnostics"]["error"])


if __name__ == "__main__":
    unittest.main()
