import unittest
from http.client import IncompleteRead
from unittest.mock import patch

from scripts import collect_rss


class FakeResponse:
    headers = {"Content-Type": "text/html; charset=utf-8"}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return "https://example.jp/news/1"

    def read(self, amount):
        raise IncompleteRead(
            b"<html><head><title>Test</title></head><body>"
            b"<p>Example cafe opens on 2027-01-10 in Matsue.</p></body></html>"
        )


class ArticleFetchResilienceTests(unittest.TestCase):
    def test_truncated_page_does_not_crash_collection(self):
        with patch.object(collect_rss.urllib.request, "urlopen",
                          return_value=FakeResponse()):
            result = collect_rss.fetch_article_excerpt("https://example.jp/news/1")
        self.assertIn("excerpt", result)


if __name__ == "__main__":
    unittest.main()
