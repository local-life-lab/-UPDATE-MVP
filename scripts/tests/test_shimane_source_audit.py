import sys
import unittest
from email.message import Message
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import audit_shimane_sources as audit


class ShimaneSourceAuditTests(unittest.TestCase):
    def test_fetch_html_retries_one_transient_network_failure(self):
        calls = {"count": 0}
        class FakeResponse:
            status = 200
            def __init__(self):
                self.headers = Message()
                self.headers["Content-Type"] = "text/html; charset=utf-8"
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return b"<html>ok</html>"
        def opener(_request, timeout):
            calls["count"] += 1
            if calls["count"] == 1:
                from urllib.error import URLError
                raise URLError("temporary timeout")
            return FakeResponse()
        with patch.object(audit, "urlopen", opener):
            self.assertEqual(audit.fetch_html("https://official.example/news"), "<html>ok</html>")
        self.assertEqual(calls["count"], 2)

    def test_fetch_html_does_not_retry_invalid_content(self):
        calls = {"count": 0}
        class FakeResponse:
            def __init__(self):
                self.headers = Message()
                self.headers["Content-Type"] = "application/json"
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return b"{}"
        def opener(_request, timeout):
            calls["count"] += 1
            return FakeResponse()
        with patch.object(audit, "urlopen", opener):
            with self.assertRaises(ValueError):
                audit.fetch_html("https://official.example/news")
        self.assertEqual(calls["count"], 1)

    def test_report_includes_all_19_municipality_coverage_rows(self):
        municipalities = ["松江市", "浜田市", "出雲市", "益田市"] + [
            "大田市", "安来市", "江津市", "雲南市", "奥出雲町",
            "飯南町", "川本町", "美郷町", "邑南町", "津和野町",
            "吉賀町", "海士町", "西ノ島町", "知夫村", "隠岐の島町",
        ]
        coverage = [
            {"municipality": name, "status": "partial" if index < 4 else "gap",
             "source_ids": [], "note": "test"}
            for index, name in enumerate(municipalities)
        ]
        config = {"prefectures": {"shimane": {
            "collection_enabled": False, "municipality_source_coverage": coverage,
            "sources": [],
        }}}
        report = audit.build_report(config, lambda _url: "")
        self.assertEqual(report["municipality_coverage_summary"]["municipality_count"], 19)
        self.assertEqual(report["municipality_coverage_summary"]["partial_count"], 4)
        self.assertEqual(report["municipality_coverage_summary"]["gap_count"], 15)
        self.assertEqual(len(report["municipality_source_coverage"]), 19)

    def test_classifies_opening_and_closing_titles(self):
        self.assertEqual(audit.classify_title("新業態 one MARUI が12月16日オープン"), "新店・開店")
        self.assertEqual(audit.classify_title("〇〇店 営業終了のお知らせ"), "閉店")
        self.assertEqual(audit.classify_title("〇〇店 リニューアルオープン"), "リニューアル")
        self.assertEqual(audit.classify_title("〇〇店 移転オープン"), "移転")
        self.assertEqual(audit.classify_title("〇〇店 12月新規オープン"), "新店・開店")

    def test_pdf_is_detected_by_signature_even_without_pdf_content_type_or_extension(self):
        source = {
            "id": "izumi", "name": "イズミ公式", "url": "https://www.izumi.co.jp/news_release/",
            "domain": "www.izumi.co.jp",
        }
        class FakeResponse:
            def __init__(self):
                self.headers = Message()
                self.headers["Content-Type"] = "application/octet-stream"
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return b"%PDF-1.4 fake-pdf"
        with patch.object(audit, "urlopen", return_value=FakeResponse()):
            payload = audit.fetch_html("https://www.izumi.co.jp/news_release/download?id=123")
        self.assertTrue(payload.startswith(b"%PDF"))

    def test_pdf_signature_detects_binary_download_without_pdf_content_type(self):
        class FakeResponse:
            def __init__(self):
                self.headers = Message()
                self.headers['Content-Type'] = 'application/octet-stream'
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return b'%PDF-1.4 sample'
        with patch.object(audit, 'urlopen', return_value=FakeResponse()):
            payload = audit.fetch_html('https://www.izumi.co.jp/news_release/download?id=1')
        self.assertTrue(payload.startswith(b'%PDF'))

    def test_pdf_reader_keeps_text_when_an_individual_page_is_damaged(self):
        class FakePage:
            def __init__(self, text, broken=False): self.text, self.broken = text, broken
            def extract_text(self):
                if self.broken: raise ValueError('damaged page')
                return self.text
        class FakeReader:
            is_encrypted = False
            pages = [FakePage('閉店のお知らせ'), FakePage('', True), FakePage('移転のお知らせ')]
        source = {'id': 'izumi', 'name': 'イズミ', 'url': 'https://www.izumi.co.jp/news_release/', 'domain': 'www.izumi.co.jp'}
        with patch('pypdf.PdfReader', return_value=FakeReader()):
            body, _ = audit.fetch_article_detail('https://www.izumi.co.jp/news_release/file.pdf', source, lambda _url: b'%PDF-1.4 sample')
        self.assertIn('閉店', body)
        self.assertIn('移転', body)
    def test_closure_and_relocation_variants_are_classified(self):
        self.assertEqual(audit.classify_title("〇〇店 最終営業日のお知らせ"), "閉店")
        self.assertEqual(audit.classify_title("〇〇店 営業を終了いたします"), "閉店")
        self.assertEqual(audit.classify_title("〇〇店 移転のお知らせ"), "移転")
        self.assertEqual(audit.classify_title("〇〇店 移転いたしました"), "移転")

    def test_excludes_campaign_event_and_pop_up_titles(self):
        for title in [
            "冬のキャンペーン開催",
            "新商品発売のお知らせ",
            "期間限定POP UP開催",
            "スタッフ募集",
        ]:
            self.assertIsNone(audit.classify_title(title))

    def test_only_same_domain_https_links_are_considered(self):
        html = """
        <a href="/news/123">新店舗がオープン</a>
        <a href="http://www.wjrsd.co.jp/news/124">新店舗がオープン</a>
        <a href="https://other.example/news">新店舗がオープン</a>
        """
        source = {
            "id": "jr", "name": "公式", "url": "https://www.wjrsd.co.jp/news/all",
            "domain": "www.wjrsd.co.jp",
        }
        row = audit.audit_source(source, lambda _: html)
        self.assertEqual(row["candidate_count"], 1)
        self.assertEqual(row["candidates"][0]["url"], "https://www.wjrsd.co.jp/news/123")
        self.assertEqual(row["candidates"][0]["status"], "未確認・公開禁止")

    def test_detail_fetch_is_attempted_when_official_headline_has_no_local_name(self):
        source = {
            "id": "jr", "name": "公式", "url": "https://www.wjrsd.co.jp/news/all",
            "domain": "www.wjrsd.co.jp", "type": "corporate_news",
            "location_aliases": {"シャミネ松江": "松江市"},
        }
        def fake_fetch(url):
            if url == source["url"]:
                return '<a href="/news/123">one MARUI が12月16日オープン 2026.11.30</a>'
            return "<html><body><h1>one MARUI</h1><p>新店舗はシャミネ松江に2026年12月16日オープンします。食料品などを扱う店舗です。</p></body></html>"
        row = audit.audit_source(source, fake_fetch)
        self.assertEqual(row["candidate_count"], 1)
        candidate = row["candidates"][0]
        self.assertEqual(candidate["detail_status"], "本文取得")
        self.assertIn("シャミネ松江", candidate["body_excerpt"])
        self.assertEqual(candidate["appraisal"]["municipality"], "松江市")


    def test_shimane_identity_and_event_date_are_extracted_but_remain_review_only(self):
        source = {
            "id": "jr", "name": "公式", "url": "https://www.wjrsd.co.jp/news/all",
            "domain": "www.wjrsd.co.jp", "type": "corporate_news",
            "location_aliases": {"シャミネ松江": "松江市"},
        }
        def fake_fetch(url):
            if url == source["url"]:
                return '<a href="/news/123">「青空カフェ」が12月16日オープン 2026.11.30</a>'
            return ("<html><body><h1>青空カフェ</h1>"
                    "<p>島根県松江市朝日町1-1に「青空カフェ」が2026年12月16日オープンします。"
                    "独立した飲食店舗として営業を開始する予定です。</p></body></html>")
        row = audit.audit_source(source, fake_fetch)
        self.assertEqual(row["candidate_count"], 1)
        candidate = row["candidates"][0]
        self.assertEqual(candidate["store_identity"]["store_name"], "青空カフェ")
        self.assertEqual(candidate["store_identity"]["address"], "島根県松江市朝日町1-1")
        self.assertEqual(candidate["store_identity"]["municipality"], "松江市")
        self.assertEqual(candidate["extracted_event_date"], "2026-12-16")
        self.assertEqual(candidate["status"], "未確認・公開禁止")

    def test_pdf_article_detail_extracts_text_from_official_pdf(self):
        source = {
            "id": "izumi", "name": "イズミ公式", "url": "https://www.izumi.co.jp/news_release/",
            "domain": "www.izumi.co.jp",
        }
        class FakePage:
            def extract_text(self):
                return "ゆめマートえづは島根県松江市に2027年春オープン予定です。"
        class FakeReader:
            is_encrypted = False
            pages = [FakePage()]
        fake_pypdf = SimpleNamespace(PdfReader=lambda *_args, **_kwargs: FakeReader())
        with patch.dict(sys.modules, {"pypdf": fake_pypdf}):
            body, published = audit.fetch_article_detail(
                "https://www.izumi.co.jp/news_release/assets/example.pdf",
                source,
                fetcher=lambda _: b"%PDF-1.4 fake-pdf",
            )
        self.assertIn("ゆめマートえづ", body)
        self.assertIn("松江市", body)
        self.assertEqual(published, "")

    def test_pdf_article_detail_rejects_invalid_binary(self):
        source = {
            "id": "izumi", "name": "イズミ公式", "url": "https://www.izumi.co.jp/news_release/",
            "domain": "www.izumi.co.jp",
        }
        with self.assertRaises(ValueError):
            audit.fetch_article_detail(
                "https://www.izumi.co.jp/news_release/assets/example.pdf",
                source,
                fetcher=lambda _: b"not a pdf",
            )

    def test_excluded_article_details_are_not_retained_in_audit_candidates(self):
        source = {
            "id": "jr", "name": "公式", "url": "https://www.wjrsd.co.jp/news/all",
            "domain": "www.wjrsd.co.jp", "type": "corporate_news",
        }
        def fake_fetch(url):
            if url == source["url"]:
                return '<a href="/news/event">新店舗オープンのお知らせ</a>'
            return "<html><body><h1>地域イベント</h1><p>商業施設で開催する催事のお知らせです。</p></body></html>"

        excluded = {
            "decision": "除外",
            "municipality": "松江市",
            "reasons": ["イベントのみ"],
        }
        with patch.object(audit, "appraise_candidate", return_value=excluded):
            row = audit.audit_source(source, fake_fetch)

        self.assertEqual(row["candidate_count"], 0)
        self.assertEqual(row["excluded_candidate_count"], 1)
        self.assertEqual(row["candidates"], [])
        self.assertEqual(row["appraisal_decision_counts"], {"除外": 1})

    def test_source_diagnostic_includes_discovery_and_detail_metrics(self):
        line = audit.format_source_diagnostic({
            "source_name": "公式情報源",
            "status": "取得成功",
            "links_scanned": 24,
            "candidate_count": 2,
            "excluded_candidate_count": 3,
            "detail_fetch_attempts": 2,
            "detail_fetch_successes": 1,
            "detail_fetch_failures": 1,
            "detail_fetch_skipped_limit": 0,
            "appraisal_decision_counts": {"保留": 1, "査定通過・人手確認必須": 1},
        })
        self.assertIn("links=24", line)
        self.assertIn("candidates=2", line)
        self.assertIn("excluded=3", line)
        self.assertIn("detail_success=1", line)
        self.assertIn("detail_fail=1", line)
        self.assertIn("保留:1", line)
        self.assertIn("査定通過・人手確認必須:1", line)

    def test_detail_fetch_limit_counts_excluded_articles(self):
        source = {
            "id": "jr", "name": "公式", "url": "https://www.wjrsd.co.jp/news/all",
            "domain": "www.wjrsd.co.jp", "type": "corporate_news",
        }
        links = "".join(
            f'<a href="/news/{index}">新店舗オープンのお知らせ {index}</a>'
            for index in range(12)
        )
        def fake_fetch(url):
            return links if url == source["url"] else (
                "<html><body><h1>記事</h1><p>島根県松江市に新店舗がオープンします。</p></body></html>"
            )
        excluded = {"decision": "除外", "municipality": "", "reasons": ["テスト除外"]}
        with patch.object(audit, "appraise_candidate", return_value=excluded):
            row = audit.audit_source(source, fake_fetch)
        self.assertEqual(row["detail_fetch_attempts"], audit.MAX_DETAIL_FETCHES_PER_SOURCE)
        self.assertEqual(row["detail_fetch_successes"], audit.MAX_DETAIL_FETCHES_PER_SOURCE)
        self.assertEqual(row["detail_fetch_skipped_limit"], 12 - audit.MAX_DETAIL_FETCHES_PER_SOURCE)
        self.assertEqual(row["candidate_count"], 0)
        self.assertEqual(row["excluded_candidate_count"], 12)

    def test_detail_fetch_failure_reason_is_counted(self):
        source = {
            "id": "jr", "name": "公式", "url": "https://www.wjrsd.co.jp/news/all",
            "domain": "www.wjrsd.co.jp", "type": "corporate_news",
        }
        def fake_fetch(url):
            if url == source["url"]:
                return '<a href="/news/1">新店舗オープンのお知らせ</a>'
            raise ValueError("unexpected content type")
        row = audit.audit_source(source, fake_fetch)
        self.assertEqual(row["detail_fetch_failures"], 1)
        self.assertEqual(row["detail_failure_reasons"], {"content_type_or_parse_error": 1})

    def test_report_only_includes_candidate_discovery_sources(self):
        config = {
            "prefectures": {
                "shimane": {
                    "collection_enabled": False,
                    "sources": [
                        {"id": "a", "name": "候補", "url": "https://a.example", "domain": "a.example",
                         "usage": "candidate_discovery", "audit_enabled": True},
                        {"id": "b", "name": "参照", "url": "https://b.example", "domain": "b.example",
                         "usage": "manual_reference_only", "audit_enabled": True},
                        {"id": "c", "name": "県の大規模小売店舗届出", "url": "https://c.example",
                         "domain": "c.example", "usage": "manual_reference_only", "audit_enabled": False},
                    ],
                }
            }
        }
        report = audit.build_report(config, lambda _: '<a href="/news">新店オープン</a>')
        self.assertEqual(report["source_count"], 1)
        self.assertFalse(report["collection_enabled"])
        self.assertFalse(report["publication_enabled"])
        self.assertIn("公開データや承認データを変更しない", report["safety_note"])
        self.assertIn("査定除外の記事詳細は候補一覧に保持せず", report["safety_note"])

    def test_added_shimane_facility_and_operator_sources_are_audit_only(self):
        from prefecture_config import load_config
        shimane = load_config()["prefectures"]["shimane"]
        sources = {source["id"]: source for source in shimane["sources"]}
        expected = {
            "aeon_matsue_official_updates": "松江市",
            "aeon_izumo_official_updates": "出雲市",
            "kirara_group_official_news": "出雲市",
            "araessa_official_news": "安来市",
            "ja_shimane_unnan_news": "雲南市",
        }
        for source_id, municipality in expected.items():
            self.assertIn(source_id, sources)
            self.assertFalse(sources[source_id]["enabled"])
            self.assertTrue(sources[source_id]["audit_enabled"])
            row = next(item for item in shimane["municipality_source_coverage"]
                       if item["municipality"] == municipality)
            self.assertIn(source_id, row["source_ids"])
        self.assertFalse(shimane["collection_enabled"])
        self.assertFalse(shimane["publication_enabled"])


if __name__ == "__main__":
    unittest.main()
