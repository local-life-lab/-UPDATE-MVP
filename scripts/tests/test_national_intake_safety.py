import unittest

try:
    from scripts import collect_national_rss
except ImportError:
    import collect_national_rss


class NationalIntakeSafetyTests(unittest.TestCase):
    def test_sources_are_broad_nationwide_discovery_feeds(self):
        sources = collect_national_rss.NATIONAL_RSS_SOURCES
        self.assertGreaterEqual(len(sources), 8)
        self.assertTrue(all(source.get("area") == ["全国"] for source in sources))
        # urllib.request requires ASCII-safe request targets; Japanese RSS queries must be percent-encoded.
        self.assertTrue(all(source["url"].isascii() for source in sources))
        urls = [source["url"] for source in sources]
        self.assertTrue(any("prtimes.jp/index.rdf" in url for url in urls))
        self.assertGreaterEqual(
            sum("news.google.com/rss/search" in url for url in urls), 7
        )
        names = [source["name"] for source in sources]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(any("閉店" in name for name in names))
        self.assertTrue(any("移転" in name or "リニューアル" in name for name in names))

    def test_all_sources_are_discovery_only_and_nationwide(self):
        for source in collect_national_rss.NATIONAL_RSS_SOURCES:
            self.assertEqual(source.get("area"), ["全国"])
            self.assertTrue(source.get("url", "").startswith("https://"))
            self.assertTrue(source.get("name"))

    def test_shared_collector_is_configured_without_regional_sources(self):
        collector = collect_national_rss.configure_collector()
        self.assertEqual(
            [source["url"] for source in collector.RSS_SOURCES],
            [source["url"] for source in collect_national_rss.NATIONAL_RSS_SOURCES],
        )
        self.assertEqual(collector.HTML_SOURCES, [])
        self.assertEqual(collector.OUTPUT_FILE.name, "national_source_candidates.json")

    def test_national_sources_do_not_mutate_regional_configuration(self):
        original = [dict(source) for source in collect_national_rss.NATIONAL_RSS_SOURCES]
        collect_national_rss.configure_collector()
        self.assertEqual(collect_national_rss.NATIONAL_RSS_SOURCES, original)


if __name__ == "__main__":
    unittest.main()

    def test_national_collector_uses_bounded_retry_and_pacing(self):
        collector = collect_national_rss.configure_collector()
        self.assertEqual(collector.RSS_FETCH_RETRIES, 2)
        self.assertEqual(collector.RSS_SOURCE_DELAY_SECONDS, 2.0)
        self.assertEqual(collector.MAX_ARTICLE_PAGE_REQUESTS, 200)
        self.assertTrue(collector.FETCH_ARTICLE_PAGES_ALWAYS)
