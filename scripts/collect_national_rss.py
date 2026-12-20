"""Collect broad nationwide store-movement discovery candidates.

This is a discovery-only intake. It never approves or publishes records.
The existing regional collectors and their Yamaguchi behavior are untouched.
"""
import json
from pathlib import Path
import sys
from urllib.parse import quote

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

import collect_rss as collector  # noqa: E402

PREFECTURE_CATALOG = ROOT / "data" / "prefecture_catalog.json"


def google_news_feed(name, query, result_limit=None):
    limit = f"&num={int(result_limit)}" if result_limit else ""
    return {
        "name": name,
        "url": (
            "https://news.google.com/rss/search?"
            f'q={quote(query, safe="()+")}&hl=ja&gl=JP&ceid=JP:ja{limit}'
        ),
        "area": ["全国"],
    }


# Generic queries retain broad coverage. The five broad prefecture groups
# were noisy and could let high-volume prefectures dominate. Add one bounded,
# prefecture-specific query per catalog entry to improve geographic coverage.
NATIONAL_RSS_SOURCES = [
    {
        "name": "PR TIMES 全国プレスリリース",
        "url": "https://prtimes.jp/index.rdf",
        "area": ["全国"],
    },
    google_news_feed(
        "Google News 全国・新店/新店舗/新規開店",
        "(新店+OR+新店舗+OR+新規開店+OR+新規出店)+when:30d",
    ),
    google_news_feed(
        "Google News 飲食・美容・小売の新規オープン",
        "(飲食店+OR+カフェ+OR+美容室+OR+ドラッグストア+OR+スーパー)+(オープン+OR+開店)+when:30d",
    ),
    google_news_feed(
        "Google News 商業施設・モールのテナント開店",
        "(商業施設+OR+ショッピングモール+OR+駅ビル)+(テナント+OR+開業+OR+オープン)+when:30d",
    ),
    google_news_feed(
        "Google News チェーン・全国初出店・新店舗",
        "(チェーン+OR+1号店+OR+初出店+OR+新店舗)+(開店+OR+出店+OR+オープン)+when:30d",
    ),
    google_news_feed(
        "Google News 店舗の閉店・営業終了",
        "(閉店+OR+営業終了+OR+閉業)+(店舗+OR+店)+when:30d",
    ),
    google_news_feed(
        "Google News 店舗の移転・改装・リニューアル",
        "(移転+OR+リニューアルオープン+OR+改装オープン)+(店舗+OR+店)+when:30d",
    ),
    google_news_feed(
        "Google News 地域企業・公式発表の新規出店",
        "(新規出店+OR+新店舗+OR+新規開業)+(公式+OR+発表+OR+出店)+when:30d",
    ),
]

with PREFECTURE_CATALOG.open(encoding="utf-8") as handle:
    PREFECTURES = json.load(handle)["prefectures"]

PREFECTURE_FEED_SOURCES = []
for prefecture in PREFECTURES:
    prefecture_name = prefecture["name"]
    store_change_query = (
        "(新店+OR+新店舗+OR+新規開店+OR+開店+OR+オープン+OR+出店+OR+閉店)"
    )
    PREFECTURE_FEED_SOURCES.append(
        google_news_feed(
            f"Google News {prefecture_name} 店舗情報",
            f'"{prefecture_name}"+{store_change_query}+when:30d',
            result_limit=40,
        )
    )

NATIONAL_RSS_SOURCES.extend(PREFECTURE_FEED_SOURCES)


def configure_collector():
    """Configure the shared, tested RSS parser for national discovery only."""
    collector.RSS_SOURCES = [dict(source) for source in NATIONAL_RSS_SOURCES]
    collector.HTML_SOURCES = []
    collector.FETCH_ARTICLE_PAGES_ALWAYS = True
    collector.RSS_FETCH_RETRIES = 2
    collector.RSS_SOURCE_DELAY_SECONDS = 2.0
    collector.MAX_ARTICLE_PAGE_REQUESTS = 300
    collector.OUTPUT_FILE = ROOT / "data" / "national_source_candidates.json"
    return collector


def main():
    configured = configure_collector()
    configured.main()
    print("全国候補収集は発見専用です。自動承認・自動公開は行いません。")


if __name__ == "__main__":
    main()
