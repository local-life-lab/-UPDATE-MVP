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

OUTPUT = ROOT / "data" / "shimane_source_audit.json"
USER_AGENT = "Mozilla/5.0 (compatible; YamaguchiLocalUpdateSourceAudit/1.0)"
TIMEOUT = 20
MAX_BYTES = 2_000_000
OPEN_WORDS = ("新店", "新店舗", "新規出店", "オープン", "開店", "開業", "出店", "open")
CLOSE_WORDS = ("閉店", "営業終了", "閉業", "閉店予定")
MOVE_WORDS = ("移転", "移転オープン")
RENEW_WORDS = ("リニューアル", "改装オープン", "改装")
EXCLUDE_WORDS = ("求人", "採用", "スタッフ募集", "イベント", "キャンペーン", "セール", "新商品", "新メニュー", "期間限定", "pop up", "popup", "ポップアップ", "周年", "発売", "販売開始")


class AnchorParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self._href = None
        self._parts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            self._href = dict(attrs).get("href")
            self._parts = []

    def handle_data(self, data):
        if self._href is not None:
            self._parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href is not None:
            title = re.sub(r"\s+", " ", " ".join(self._parts)).strip()
            if title and self._href:
                self.links.append((title, self._href))
            self._href = None
            self._parts = []


def classify_title(title):
    lowered = title.casefold()
    if any(word.casefold() in lowered for word in EXCLUDE_WORDS):
        return None
    if any(word.casefold() in lowered for word in OPEN_WORDS):
        return "新店・開店"
    if any(word.casefold() in lowered for word in CLOSE_WORDS):
        return "閉店"
    if any(word.casefold() in lowered for word in MOVE_WORDS):
        return "移転"
    if any(word.casefold() in lowered for word in RENEW_WORDS):
        return "リニューアル"
    return None


def fetch_html(url):
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=TIMEOUT) as response:
        content_type = response.headers.get("Content-Type", "")
        if "html" not in content_type.lower():
            raise ValueError(f"unexpected content type: {content_type}")
        payload = response.read(MAX_BYTES + 1)
        if len(payload) > MAX_BYTES:
            raise ValueError("response exceeds size limit")
        charset = response.headers.get_content_charset() or "utf-8"
    return payload.decode(charset, errors="replace")


def audit_source(source, fetcher=fetch_html):
    row = {
        "source_id": source["id"],
        "source_name": source["name"],
        "source_url": source["url"],
        "status": "取得失敗",
        "links_scanned": 0,
        "candidate_count": 0,
        "candidates": [],
        "error": "",
    }
    try:
        html = fetcher(source["url"])
        parser = AnchorParser()
        parser.feed(html)
        seen = set()
        for title, href in parser.links:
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
            row["candidates"].append({
                "title": title,
                "url": url,
                "category": category,
                "area": [],
                "prefecture_candidate": "島根県（記事本文・所在地の確認が必要）",
                "source_name": source["name"],
                "source_url": source["url"],
                "status": "未確認・公開禁止",
                "review_note": "一覧ページの見出しから抽出した確認候補。県内店舗かどうかを含め、記事本文・所在地・日付・現在の営業状況は未確認。",
            })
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
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "prefecture": "島根県",
        "mode": "read_only_source_audit",
        "collection_enabled": shimane.get("collection_enabled", False),
        "publication_enabled": False,
        "source_count": len(results),
        "reachable_source_count": sum(x["status"] == "取得成功" for x in results),
        "candidate_count": sum(x["candidate_count"] for x in results),
        "sources": results,
        "safety_note": "このレポートは一覧ページの見出し抽出のみ。候補はすべて未確認・公開禁止で、公開データや承認データを変更しない。",
    }


def main():
    config = load_config()
    report = build_report(config)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"島根県公式情報源点検: {report['reachable_source_count']}/{report['source_count']}件取得、見出し候補{report['candidate_count']}件")
    print(f"レポート: {OUTPUT}")


if __name__ == "__main__":
    main()
