import json
import unittest

try:
    from scripts import collect_national_rss
except ImportError:
    import collect_national_rss


class NationalIntakeSafetyTests(unittest.TestCase):
    def test_sources_are_broad_nationwide_discovery_feeds(self):
        sources = collect_national_rss.NATIONAL_RSS_SOURCES
        national_sources = [
            source for source in sources
            if source not in collect_national_rss.REGIONAL_RSS_SOURCES
        ]
        self.assertGreaterEqual(len(national_sources), 13)
        self.assertTrue(all(source.get("area") == ["全国"] for source in national_sources))
        # urllib.request requires ASCII-safe request targets; Japanese RSS queries must be percent-encoded.
        self.assertTrue(all(source["url"].isascii() for source in sources))
        urls = [source["url"] for source in sources]
        self.assertTrue(any("prtimes.jp/index.rdf" in url for url in urls))
        self.assertGreaterEqual(
            sum("news.google.com/rss/search" in url for url in urls), 12
        )
        names = [source["name"] for source in sources]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(any("閉店" in name for name in names))
        self.assertTrue(any("移転" in name or "リニューアル" in name for name in names))

    def test_regional_sources_use_live_candidate_publishers_and_verified_coverage(self):
        sources = collect_national_rss.REGIONAL_RSS_SOURCES
        self.assertGreaterEqual(len(sources), 8)
        urls = [source["url"] for source in sources]
        self.assertEqual(len(urls), len(set(urls)))
        self.assertIn("https://yamaguchi.keizai.biz/rss.xml", urls)
        self.assertNotIn("https://yamaguchi.keizai.biz/rss/", urls)
        self.assertTrue(all(url.startswith("https://") for url in urls))
        self.assertTrue(all(source.get("area_scope_verified") is True for source in sources))
        self.assertTrue(all(source.get("area") not in (None, [], ["全国"]) for source in sources))
        names = [source["name"] for source in sources]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(any("号外NET" in name for name in names))
        self.assertTrue(any("名古屋情報通" in name for name in names))
        self.assertTrue(any("はまこれ横浜" in name for name in names))

    def test_prefecture_aware_queries_cover_all_47_prefectures(self):
        groups = collect_national_rss.PREFECTURE_GROUPS
        flattened = [prefecture for group in groups for prefecture in group]
        self.assertEqual(len(groups), 5)
        self.assertEqual(len(flattened), 47)
        self.assertEqual(len(flattened), len(set(flattened)))
        self.assertIn("島根県", flattened)
        self.assertIn("山口県", flattened)
        group_sources = [
            source for source in collect_national_rss.NATIONAL_RSS_SOURCES
            if "都道府県名付き店舗情報グループ" in source["name"]
        ]
        self.assertEqual(len(group_sources), 5)
        self.assertTrue(all(source.get("area") == ["全国"] for source in group_sources))

    def test_all_sources_are_discovery_only_and_nationwide(self):
        for source in collect_national_rss.NATIONAL_RSS_SOURCES:
            self.assertTrue(source.get("url", "").startswith("https://"))
            self.assertTrue(source.get("name"))
            if source in collect_national_rss.REGIONAL_RSS_SOURCES:
                self.assertTrue(source.get("area_scope_verified"))
                self.assertNotEqual(source.get("area"), ["全国"])
            else:
                self.assertEqual(source.get("area"), ["全国"])

    def test_shared_collector_is_configured_without_regional_sources(self):
        collector = collect_national_rss.configure_collector()
        self.assertEqual(
            [source["url"] for source in collector.RSS_SOURCES],
            [source["url"] for source in collect_national_rss.NATIONAL_RSS_SOURCES],
        )
        self.assertEqual(
            [source["url"] for source in collector.HTML_SOURCES],
            [source["url"] for source in collect_national_rss.NATIONAL_HTML_SOURCES],
        )
        self.assertEqual(collector.OUTPUT_FILE.name, "national_source_candidates.json")

    def test_google_news_publisher_url_extracts_canonical_and_og_metadata(self):
        collector = collect_national_rss.configure_collector()
        page = """
        <html><head>
        <meta content="https://publisher.example/news/123" property="og:url">
        <link href="https://publisher.example/news/123" rel="canonical">
        </head></html>
        """
        self.assertEqual(
            collector.extract_google_news_publisher_url(
                page,
                "https://news.google.com/rss/articles/example?oc=5",
            ),
            "https://publisher.example/news/123",
        )

    def test_google_news_publisher_url_rejects_google_and_non_wrapper_pages(self):
        collector = collect_national_rss.configure_collector()
        page = """
        <html><head>
        <meta property="og:url" content="https://news.google.com/articles/example">
        <link rel="canonical" href="https://www.google.com/search?q=example">
        </head></html>
        """
        self.assertEqual(
            collector.extract_google_news_publisher_url(
                page,
                "https://news.google.com/rss/articles/example",
            ),
            "",
        )
        self.assertEqual(
            collector.extract_google_news_publisher_url(
                '<meta property="og:url" content="https://publisher.example/a">',
                "https://publisher.example/a",
            ),
            "",
        )

    def test_national_sources_do_not_mutate_regional_configuration(self):
        original = [dict(source) for source in collect_national_rss.NATIONAL_RSS_SOURCES]
        collect_national_rss.configure_collector()
        self.assertEqual(collect_national_rss.NATIONAL_RSS_SOURCES, original)

    def test_google_news_batchexecute_body_uses_signed_article_parameters(self):
        collector = collect_national_rss.configure_collector()
        body = collector.build_google_news_batchexecute_body(
            "opaque-article-id",
            {"sg": "signed-value", "ts": 1766200000},
        )
        self.assertIn("f.req=", body)
        self.assertIn("Fbv4je", body)
        self.assertIn("opaque-article-id", body)
        self.assertIn("signed-value", body)

    def test_google_news_batchexecute_response_extracts_only_external_http_url(self):
        collector = collect_national_rss.configure_collector()
        payload = json.dumps(["garturlreq", "https://publisher.example/article/42"])
        response_row = ["wrb.fr", "Fbv4je", json.dumps(payload), None, None, None]
        response = ")]}'\n" + json.dumps([[response_row]])
        self.assertEqual(
            collector.parse_google_news_batch_response(response),
            "https://publisher.example/article/42",
        )
        google_payload = json.dumps(["garturlreq", "https://news.google.com/articles/x"])
        google_row = ["wrb.fr", "Fbv4je", json.dumps(google_payload), None, None, None]
        self.assertEqual(
            collector.parse_google_news_batch_response(")]}'\n" + json.dumps([[google_row]])),
            "",
        )

    def test_google_news_resolution_requires_signed_wrapper_parameters(self):
        collector = collect_national_rss.configure_collector()
        url, status = collector.resolve_google_news_article_url(
            "https://news.google.com/rss/articles/opaque-id",
            "<html><body>no signature</body></html>",
        )
        self.assertEqual(url, "")
        self.assertEqual(status, "signature_missing")

    def test_publisher_resolution_method_is_preserved_after_publisher_fetch(self):
        collector = collect_national_rss.configure_collector()
        wrapper_page_data = {"publisher_resolution_status": "resolved"}
        publisher_page_data = {"fetch_status": "excerpt_found", "excerpt": "店舗情報"}
        publisher_resolution_status = wrapper_page_data.get(
            "publisher_resolution_status", "not_attempted"
        )
        merged_page_data = {**wrapper_page_data, **publisher_page_data}
        self.assertNotIn("publisher_resolution_status", publisher_page_data)
        self.assertEqual(
            collector.google_news_resolution_method(publisher_resolution_status),
            "google_news_batchexecute",
        )
        self.assertEqual(merged_page_data.get("publisher_resolution_status"), "resolved")
        self.assertEqual(
            collector.google_news_resolution_method(merged_page_data.get("publisher_resolution_status")),
            "google_news_batchexecute",
        )


    def test_article_fetch_priority_prefers_store_location_evidence(self):
        collector = collect_national_rss.configure_collector()
        strong = {
            "url": "https://publisher.example/store",
            "title": "新店舗カフェが福岡県福岡市にオープン",
            "description": "店舗所在地：福岡県福岡市中央区。12月開店予定。",
            "published_date": "2026-12-20T00:00:00+09:00",
            "freshness": "直近30日",
            "priority": 1,
        }
        weak = {
            "url": "https://publisher.example/story",
            "title": "企業の新事業を発表",
            "description": "本社所在地：東京都港区。会社概要を紹介します。",
            "published_date": "2026-12-20T00:00:00+09:00",
            "freshness": "直近30日",
            "priority": 1,
        }
        self.assertLess(
            collector.article_fetch_priority(strong)[0],
            collector.article_fetch_priority(weak)[0],
        )

    def test_article_fetch_priority_deprioritizes_non_store_opening_noise(self):
        collector = collect_national_rss.configure_collector()
        store = {
            "url": "https://publisher.example/store",
            "title": "新店舗カフェが福岡市にオープン",
            "description": "福岡市中央区に新しいカフェが開店します。",
            "published_date": "2026-12-20T00:00:00+09:00",
            "freshness": "直近30日",
            "priority": 1,
        }
        noise = {
            "url": "https://publisher.example/event",
            "title": "ゴルフ大会オープンが開幕",
            "description": "大会の結果とキャンペーン情報を紹介します。",
            "published_date": "2026-12-20T00:00:00+09:00",
            "freshness": "直近30日",
            "priority": 1,
        }
        self.assertLess(
            collector.article_fetch_priority(store)[0],
            collector.article_fetch_priority(noise)[0],
        )

    def test_national_html_sources_are_regional_and_domain_scoped(self):
        sources = collect_national_rss.NATIONAL_HTML_SOURCES
        self.assertGreaterEqual(len(sources), 3)
        for source in sources:
            self.assertTrue(source["url"].startswith("https://"))
            self.assertTrue(source.get("allowed_domains"))
            self.assertTrue(all(domain and "." in domain for domain in source["allowed_domains"]))
        regional = [source for source in sources if source.get("area_scope_verified")]
        self.assertTrue(any("兵庫県" in source["name"] for source in regional))
        self.assertTrue(any("葛飾" in source["name"] for source in regional))
        self.assertTrue(any(source.get("area") == ["全国"] for source in sources))

    def test_html_sources_exclude_known_category_and_listing_pages(self):
        collector = collect_national_rss.configure_collector()
        sources = {
            source["name"]: source
            for source in collect_national_rss.NATIONAL_HTML_SOURCES
        }
        katsushika = sources["葛飾つうしん（東京都葛飾区・開店閉店）"]
        kaiten = sources["開店閉店.com（全国・地域別一覧）"]
        self.assertTrue(collector.is_non_article_listing_path("/openclosed/open", katsushika))
        self.assertTrue(collector.is_non_article_listing_path("/openclosed/closed", katsushika))
        self.assertTrue(collector.is_non_article_listing_path("/area-close/", kaiten))
        self.assertTrue(collector.is_non_article_listing_path("/kaiten-gyousyubetsu/", kaiten))
        self.assertTrue(collector.is_non_article_listing_path("/category/store/", {}))
        self.assertFalse(collector.is_non_article_listing_path("/31672.html", katsushika))
        self.assertFalse(collector.is_non_article_listing_path("/ramen-kiou-sannomiyakitanosaka/", kaiten))

    def test_national_collector_uses_bounded_retry_and_pacing(self):
        collector = collect_national_rss.configure_collector()
        self.assertEqual(collector.RSS_FETCH_RETRIES, 2)
        self.assertEqual(collector.RSS_SOURCE_DELAY_SECONDS, 2.0)
        self.assertEqual(collector.MAX_ARTICLE_PAGE_REQUESTS, 300)
        self.assertTrue(collector.FETCH_ARTICLE_PAGES_ALWAYS)
        self.assertEqual(collector.GOOGLE_NEWS_RESOLUTION_DELAY_SECONDS, 2.0)
        self.assertEqual(collector.GOOGLE_NEWS_RPC_RETRIES, 2)
        self.assertEqual(collector.GOOGLE_NEWS_RPC_RETRY_BASE_SECONDS, 4)


if __name__ == "__main__":
    unittest.main()
