import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "collect_rss.py"
spec = importlib.util.spec_from_file_location("collect_rss", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class RssCandidateMergeTests(unittest.TestCase):
    def candidate(self, title, url, area, categories=None, description="", published_date=""):
        return {
            "title": title,
            "url": url,
            "area": [area],
            "categories": categories or ["新店・開店"],
            "description": description,
        } | ({"published_date": published_date} if published_date else {})

    def test_same_title_with_different_urls_is_kept_separate(self):
        rows = [
            self.candidate("同名店舗がオープン", "https://news.example/a", "宇部市"),
            self.candidate("同名店舗がオープン", "https://news.example/b", "下関市"),
        ]
        merged = module.merge_candidates(rows)
        self.assertEqual(len(merged), 2)
        self.assertEqual({row["area"][0] for row in merged}, {"宇部市", "下関市"})

    def test_same_title_with_different_sources_is_not_assumed_duplicate(self):
        rows = [
            self.candidate("カフェがオープン", "https://media-one.example/story", "山口市"),
            self.candidate("カフェがオープン", "https://media-two.example/story", "防府市"),
        ]
        self.assertEqual(len(module.merge_candidates(rows)), 2)

    def test_tracking_parameter_variants_of_same_url_are_merged(self):
        rows = [
            self.candidate("宇部にカフェがオープン", "https://news.example/story?utm_source=rss", "宇部市"),
            self.candidate("宇部にカフェがオープン", "https://news.example/story?fbclid=abc", "山口県内", ["移転"], "詳しい本文"),
        ]
        merged = module.merge_candidates(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(set(merged[0]["area"]), {"宇部市", "山口県内"})
        self.assertEqual(set(merged[0]["categories"]), {"新店・開店", "移転"})
        self.assertEqual(merged[0]["description"], "詳しい本文")

    def test_same_url_preserves_all_source_names_for_quality_reporting(self):
        rows = [
            self.candidate("同じ記事", "https://news.example/story", "山口市") | {"source_name": "媒体A"},
            self.candidate("同じ記事", "https://news.example/story?utm_source=rss", "山口市") | {"source_name": "媒体B"},
        ]
        merged = module.merge_candidates(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(set(merged[0]["source_names"]), {"媒体A", "媒体B"})

    def test_same_url_merges_missing_publication_date(self):
        rows = [
            self.candidate("新店オープン", "https://news.example/story", "宇部市"),
            self.candidate("別表記のタイトル", "https://news.example/story", "宇部市", published_date="2026-11-18T09:00:00+09:00"),
        ]
        merged = module.merge_candidates(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["published_date"], "2026-11-18T09:00:00+09:00")

    def test_extracts_jsonld_date_published_from_article_graph(self):
        page = """
        <html><head>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@graph": [
            {"@type": "Organization", "name": "媒体"},
            {"@type": "NewsArticle", "headline": "新店オープン",
             "datePublished": "2026-12-01T08:30:00+09:00"}
          ]
        }
        </script>
        </head></html>
        """
        dates = module.extract_jsonld_published_dates(page)
        self.assertEqual(dates, ["2026-12-01T08:30:00+09:00"])
        self.assertIsNotNone(module.parse_date(dates[0]))

    def test_atom_updated_is_not_misclassified_as_publication_date(self):
        import xml.etree.ElementTree as ET
        item = ET.fromstring(
            '<entry xmlns="http://www.w3.org/2005/Atom">'
            '<updated>2026-12-02T10:00:00+09:00</updated>'
            '</entry>'
        )
        self.assertIsNone(module.extract_published_date(item))

    def test_atom_published_is_used_as_publication_date(self):
        import xml.etree.ElementTree as ET
        item = ET.fromstring(
            '<entry xmlns="http://www.w3.org/2005/Atom">'
            '<published>2026-12-01T10:00:00+09:00</published>'
            '</entry>'
        )
        self.assertEqual(
            module.extract_published_date(item).isoformat(),
            "2026-12-01T10:00:00+09:00",
        )

    def test_generic_time_datetime_is_not_assumed_to_be_publication_date(self):
        parser = module.ArticleTextParser()
        parser.feed('<article><time datetime="2026-12-01">12月1日オープン</time></article>')
        self.assertEqual(parser.meta_dates, [])

    def test_semantic_publication_time_is_extracted(self):
        cases = [
            '<time itemprop="datePublished" datetime="2026-11-30">',
            '<time class="entry-date published" datetime="2026-11-30">',
            '<time id="pubdate" datetime="2026-11-30">',
        ]
        for markup in cases:
            with self.subTest(markup=markup):
                parser = module.ArticleTextParser()
                parser.feed(markup + '公開</time>')
                self.assertEqual(parser.meta_dates, ["2026-11-30"])

    def test_ignores_invalid_jsonld_and_unpublished_metadata(self):
        page = """
        <script type="application/ld+json">{invalid json}</script>
        <script type="application/ld+json">
        {"@type": "NewsArticle", "dateModified": "2026-12-02"}
        </script>
        """
        self.assertEqual(module.extract_jsonld_published_dates(page), [])


if __name__ == "__main__":
    unittest.main()
