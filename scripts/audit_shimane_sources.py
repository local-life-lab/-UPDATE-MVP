#!/usr/bin/env python3
"""Read-only audit of Shimane official source indexes; never publishes or approves."""
import json
import re
import sys
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from prefecture_config import load_config
from prefecture_appraisal import appraise_candidate, collector as appraisal_collector

OUTPUT = ROOT / "data" / "shimane_source_audit.json"
USER_AGENT = "Mozilla/5.0 (compatible; YamaguchiLocalUpdateSourceAudit/1.0)"
TIMEOUT = 20
MAX_BYTES = 2_000_000
NETWORK_RETRIES = 1
MAX_DETAIL_FETCHES_PER_SOURCE = 10
OPEN_WORDS = ("新店", "新店舗", "新規出店", "オープン", "開店", "開業", "出店", "open")
CLOSE_WORDS = ("閉店", "営業終了", "営業を終了", "閉業", "最終営業日", "閉店予定")
MOVE_WORDS = ("移転", "移転オープン", "移転のお知らせ", "移転しました", "移転いたしました")
RENEW_WORDS = ("リニューアル", "改装オープン", "改装")
EXCLUDE_WORDS = ("求人", "採用", "スタッフ募集", "イベント", "キャンペーン", "セール", "新商品", "新メニュー", "期間限定", "pop up", "popup", "ポップアップ", "周年", "発売", "販売開始")


class AnchorParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self._href = None
        self._parts = []
        self._last_date = ""

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            self._href = dict(attrs).get("href")
            self._parts = []

    def handle_data(self, data):
        date_match = re.search(r"20\d{2}[./年-]\d{1,2}[./月-]\d{1,2}", data)
        if date_match:
            self._last_date = date_match.group(0)
        if self._href is not None:
            self._parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href is not None:
            title = re.sub(r"\s+", " ", " ".join(self._parts)).strip()
            if title and self._href:
                self.links.append((title, self._href, self._last_date))
            self._href = None
            self._parts = []


def normalize_list_date(value):
    """Normalize dates displayed beside a source-index link or in its title."""
    match = re.search(r"(20\d{2})[./年-](\d{1,2})[./月-](\d{1,2})", value or "")
    if not match:
        return ""
    year, month, day = (int(part) for part in match.groups())
    try:
        return f"{year:04d}-{month:02d}-{day:02d}"
    except ValueError:
        return ""


def classify_title(title):
    lowered = title.casefold()
    if any(word.casefold() in lowered for word in EXCLUDE_WORDS):
        return None
    # More specific store-change types must win over the generic "オープン"
    # token. "リニューアルオープン" is not a new-store opening.
    if any(word.casefold() in lowered for word in CLOSE_WORDS):
        return "閉店"
    if any(word.casefold() in lowered for word in MOVE_WORDS):
        return "移転"
    if any(word.casefold() in lowered for word in RENEW_WORDS):
        return "リニューアル"
    if any(word.casefold() in lowered for word in OPEN_WORDS):
        return "新店・開店"
    return None


def fetch_html(url):
    """Fetch official source content with one bounded retry for transient network errors."""
    request = Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(NETWORK_RETRIES + 1):
        try:
            with urlopen(request, timeout=TIMEOUT) as response:
                content_type = response.headers.get("Content-Type", "").lower()
                payload = response.read(MAX_BYTES + 1)
                if len(payload) > MAX_BYTES:
                    raise ValueError("response exceeds size limit")
                if payload.startswith(b"%PDF") or "pdf" in content_type or urlparse(url).path.lower().endswith(".pdf"):
                    if not payload.startswith(b"%PDF"):
                        raise ValueError("PDF response does not have a valid signature")
                    return payload
                if "html" not in content_type:
                    raise ValueError(f"unexpected content type: {content_type}")
                charset = response.headers.get_content_charset() or "utf-8"
            return payload.decode(charset, errors="replace")
        except (URLError, TimeoutError, OSError):
            if attempt >= NETWORK_RETRIES:
                raise


class ArticleDetailParser(HTMLParser):
    """Extract visible article text and explicit publication metadata."""
    TEXT_TAGS = {"h1", "h2", "p", "li"}
    SKIP_TAGS = {"script", "style", "noscript"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip_depth = 0
        self.capture_depth = 0
        self.published_date = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in self.SKIP_TAGS:
            self.skip_depth += 1
        if self.skip_depth:
            return
        if tag in self.TEXT_TAGS:
            self.capture_depth += 1
        if tag == "meta":
            key = (attrs.get("property") or attrs.get("name") or "").lower()
            if key in {"article:published_time", "date", "datepublished", "publishdate"}:
                self.published_date = attrs.get("content", "") or self.published_date
        if tag == "time" and attrs.get("datetime"):
            self.published_date = attrs["datetime"]

    def handle_endtag(self, tag):
        if tag in self.SKIP_TAGS and self.skip_depth:
            self.skip_depth -= 1
        elif tag in self.TEXT_TAGS and self.capture_depth:
            self.capture_depth -= 1

    def handle_data(self, data):
        if not self.skip_depth and self.capture_depth:
            value = re.sub(r"\s+", " ", data).strip()
            if value:
                self.parts.append(value)


def fetch_article_detail(url, source, fetcher=fetch_html):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc.lower() != source["domain"].lower():
        raise ValueError("article URL is outside the configured official domain")
    payload = fetcher(url)
    if isinstance(payload, bytes):
        if not payload.startswith(b"%PDF"):
            raise ValueError("binary article response is not a valid PDF")
        try:
            from io import BytesIO
            from pypdf import PdfReader
        except ImportError as error:
            raise ValueError("PDF text extraction dependency pypdf is not installed") from error
        reader = PdfReader(BytesIO(payload), strict=False)
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as error:
                raise ValueError("PDF is encrypted and cannot be read") from error
        page_text = []
        for page in reader.pages[:12]:
            try:
                page_text.append(page.extract_text() or "")
            except Exception:
                # A damaged page must not discard readable text from the rest of the PDF.
                page_text.append("")
        body = re.sub(r"\s+", " ", " ".join(page_text)).strip()
        return body[:5000], ""
    parser = ArticleDetailParser()
    parser.feed(str(payload))
    body = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    return body[:5000], parser.published_date


def audit_source(source, fetcher=fetch_html):
    row = {
        "source_id": source["id"],
        "source_name": source["name"],
        "source_url": source["url"],
        "status": "取得失敗",
        "links_scanned": 0,
        "candidate_count": 0,
        "excluded_candidate_count": 0,
        "detail_fetch_attempts": 0,
        "detail_fetch_successes": 0,
        "detail_fetch_failures": 0,
        "detail_fetch_skipped_limit": 0,
        "detail_failure_reasons": {},
        "appraisal_decision_counts": {},
        "candidates": [],
        "error": "",
    }
    try:
        html = fetcher(source["url"])
        parser = AnchorParser()
        parser.feed(html)
        seen = set()
        for title, href, listed_date in parser.links:
            url = urljoin(source["url"], href)
            parsed = urlparse(url)
            if parsed.scheme != "https" or parsed.netloc.lower() != source["domain"].lower():
                continue
            if url.rstrip("/") == source["url"].rstrip("/"):
                continue
            row["links_scanned"] += 1
            category = classify_title(title)
            if not category or url in seen:
                continue
            seen.add(url)
            published_date = normalize_list_date(listed_date) or normalize_list_date(title)
            candidate = {
                "title": title,
                "url": url,
                "category": category,
                "area": [],
                "prefecture_candidate": "島根県",
                "source_name": source["name"],
                "source_url": source["url"],
                "status": "未確認・公開禁止",
            }
            appraisal_candidate = dict(candidate)
            appraisal_candidate["title"] = re.sub(r"\bOPEN\b", "オープン", title, flags=re.IGNORECASE)
            appraisal_candidate["published_date"] = published_date
            # Official corporate headlines may omit the local facility name.
            # Fetch a bounded number of article details before judging geography.
            # Count every attempted fetch, including articles later excluded by appraisal.
            # Previously the limit was derived from retained candidates, so excluded
            # articles did not consume the limit and a source could fetch indefinitely.
            if row["detail_fetch_attempts"] < MAX_DETAIL_FETCHES_PER_SOURCE:
                row["detail_fetch_attempts"] += 1
                try:
                    body, published_date_from_detail = fetch_article_detail(url, source, fetcher=fetcher)
                    row["detail_fetch_successes"] += 1
                    candidate["body_excerpt"] = body
                    candidate["published_date"] = published_date or published_date_from_detail
                    appraisal_candidate["body_excerpt"] = body
                    appraisal_candidate["published_date"] = candidate["published_date"]
                    candidate["detail_status"] = "本文取得"
                except (HTTPError, URLError, TimeoutError, OSError, ValueError) as detail_error:
                    row["detail_fetch_failures"] += 1
                    if isinstance(detail_error, HTTPError):
                        failure_key = f"http_{detail_error.code}"
                    elif isinstance(detail_error, (URLError, TimeoutError)):
                        failure_key = "network_or_timeout"
                    elif isinstance(detail_error, ValueError):
                        failure_key = "content_type_or_parse_error"
                    else:
                        failure_key = type(detail_error).__name__
                    failures = row["detail_failure_reasons"]
                    failures[failure_key] = failures.get(failure_key, 0) + 1
                    candidate["published_date"] = published_date
                    appraisal_candidate["published_date"] = published_date
                    candidate["detail_status"] = "本文取得失敗"
                    candidate["detail_error"] = str(detail_error)[:160]
            else:
                row["detail_fetch_skipped_limit"] += 1
                candidate["detail_status"] = "取得上限・未確認"
            appraisal = appraise_candidate(appraisal_candidate, "shimane", source=source)
            candidate["appraisal"] = appraisal
            decision = appraisal.get("decision", "保留")
            row["appraisal_decision_counts"][decision] = row["appraisal_decision_counts"].get(decision, 0) + 1
            candidate["area"] = [appraisal["municipality"]] if appraisal["municipality"] else []
            # Shared conservative extraction is review evidence, never approval.
            shimane_config = load_config()["prefectures"]["shimane"]
            identity = appraisal_collector.extract_explicit_store_identity(
                title, candidate.get("body_excerpt", ""), prefecture=shimane_config
            )
            candidate["store_identity"] = {
                "store_name": identity.get("store_name", ""),
                "store_name_candidates": identity.get("store_name_candidates", []),
                "store_name_extraction_status": identity.get("store_name_extraction_status", "候補なし"),
                "address": identity.get("address", ""),
                "address_candidates": identity.get("address_candidates", []),
                "address_extraction_status": identity.get("address_extraction_status", "候補なし"),
                "municipality": identity.get("municipality", ""),
                "opening_status_evidence": identity.get("opening_status_evidence", ""),
            }
            candidate["extracted_event_date"] = appraisal_collector.extract_event_date(
                title, candidate.get("body_excerpt", ""), candidate.get("published_date", "")
            )
            if decision not in {"査定通過・人手確認必須", "保留"}:
                # Rejected items are counted for quality monitoring only.
                # Do not retain their title, URL, body, or other article details.
                row["excluded_candidate_count"] += 1
                continue
            candidate["review_note"] = "査定結果は確認補助です。候補はすべて未確認・公開禁止で、自動承認・公開には使用しません。"
            row["candidates"].append(candidate)
        row["candidate_count"] = len(row["candidates"])
        row["status"] = "取得成功"
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as error:
        row["error"] = str(error)[:200]
    return row


def build_report(config, fetcher=fetch_html):
    shimane = config["prefectures"]["shimane"]
    results = [
        audit_source(source, fetcher)
        for source in shimane.get("sources", [])
        if source.get("audit_enabled") and source.get("usage") == "candidate_discovery"
    ]
    appraisal_counts = {}
    source_metrics = {
        "source_count": len(results),
        "reachable_source_count": sum(row["status"] == "取得成功" for row in results),
        "unreachable_source_count": sum(row["status"] != "取得成功" for row in results),
        "links_scanned": sum(row["links_scanned"] for row in results),
        "candidate_count": sum(row["candidate_count"] for row in results),
        "excluded_candidate_count": sum(row["excluded_candidate_count"] for row in results),
        "detail_fetch_attempts": sum(row["detail_fetch_attempts"] for row in results),
        "detail_fetch_successes": sum(row["detail_fetch_successes"] for row in results),
        "detail_fetch_failures": sum(row["detail_fetch_failures"] for row in results),
        "detail_fetch_skipped_limit": sum(row["detail_fetch_skipped_limit"] for row in results),
        "detail_failure_reasons": {},
    }
    for source_result in results:
        for reason, count in source_result["detail_failure_reasons"].items():
            source_metrics["detail_failure_reasons"][reason] = source_metrics["detail_failure_reasons"].get(reason, 0) + count
    attempts = source_metrics["detail_fetch_attempts"]
    source_metrics["detail_fetch_success_rate"] = (
        round(source_metrics["detail_fetch_successes"] / attempts, 3) if attempts else None
    )
    for source_result in results:
        for decision, count in source_result["appraisal_decision_counts"].items():
            appraisal_counts[decision] = appraisal_counts.get(decision, 0) + count
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "prefecture": "島根県",
        "mode": "read_only_source_audit",
        "collection_enabled": shimane.get("collection_enabled", False),
        "review_only_mode": shimane.get("review_only_mode", False),
        "publication_enabled": False,
        "source_count": len(results),
        "municipality_source_coverage": shimane.get("municipality_source_coverage", []),
        "municipality_coverage_summary": {
            "municipality_count": len(shimane.get("municipality_source_coverage", [])),
            "partial_count": sum(
                item.get("status") == "partial"
                for item in shimane.get("municipality_source_coverage", [])
            ),
            "gap_count": sum(
                item.get("status") == "gap"
                for item in shimane.get("municipality_source_coverage", [])
            ),
        },
        "reachable_source_count": sum(x["status"] == "取得成功" for x in results),
        "candidate_count": sum(x["candidate_count"] for x in results),
        "excluded_candidate_count": sum(x["excluded_candidate_count"] for x in results),
        "appraisal_counts": appraisal_counts,
        "source_metrics": source_metrics,
        "sources": results,
        "safety_note": "山口県の本番収集で使う店舗・イベント・所在地・鮮度の査定ロジックを共通利用した確認レポート。本文未取得や根拠不足は保留。査定除外の記事詳細は候補一覧に保持せず、件数のみ集計。候補はすべて未確認・公開禁止で、公開データや承認データを変更しない。",
    }


def format_source_diagnostic(source_result):
    """Return a compact, content-safe per-source summary for Actions logs."""
    decisions = source_result.get("appraisal_decision_counts", {})
    decision_text = ", ".join(
        f"{name}:{count}" for name, count in sorted(decisions.items())
    ) or "なし"
    return (
        f"[島根監査] {source_result.get('source_name', source_result.get('source_id', 'unknown'))}: "
        f"status={source_result.get('status', 'unknown')}, "
        f"links={source_result.get('links_scanned', 0)}, "
        f"candidates={source_result.get('candidate_count', 0)}, "
        f"excluded={source_result.get('excluded_candidate_count', 0)}, "
        f"detail_attempts={source_result.get('detail_fetch_attempts', 0)}, "
        f"detail_success={source_result.get('detail_fetch_successes', 0)}, "
        f"detail_fail={source_result.get('detail_fetch_failures', 0)}, "
        f"detail_skipped={source_result.get('detail_fetch_skipped_limit', 0)}, "
        f"detail_errors=({source_result.get('detail_failure_reasons', {})}), "
        f"decisions=({decision_text})"
    )


def main():
    config = load_config()
    report = build_report(config)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"島根県公式情報源点検: {report['reachable_source_count']}/{report['source_count']}件取得、見出し候補{report['candidate_count']}件")
    for source_result in report["sources"]:
        print(format_source_diagnostic(source_result))
    print(f"レポート: {OUTPUT}")


if __name__ == "__main__":
    main()
