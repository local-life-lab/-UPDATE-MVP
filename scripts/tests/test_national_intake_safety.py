import unittest

import collect_national_rss


class NationalIntakeSafetyTests(unittest.TestCase):
    def test_sources_are_broad_nationwide_discovery_feeds(self):
        sources = collect_national_rss.NATIONAL_RSS_SOURCES
        self.assertGreaterEqual(len(sources), 2)
        self.assertTrue(all(source.get("area") == ["全国"] for source in sources))
        urls = [source["url"] for source in sources]
        self.assertTrue(any("prtimes.jp/index.rdf" in url for url in urls))
        self.assertTrue(any("news.google.com/rss/search" in url for url in urls))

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
