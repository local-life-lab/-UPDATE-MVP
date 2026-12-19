"""Collect broad nationwide store-movement discovery candidates.

This is a discovery-only intake. It never approves or publishes records.
The existing regional collectors and their Yamaguchi behavior are untouched.
"""
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

import collect_rss as collector  # noqa: E402

NATIONAL_RSS_SOURCES = [
    {
        "name": "PR TIMES 全国プレスリリース",
        "url": "https://prtimes.jp/index.rdf",
        "area": ["全国"],
    },
    {
        "name": "Google News 全国・開店関連検索",
        "url": (
            "https://news.google.com/rss/search?"
            "q=(新店+OR+新規オープン+OR+開店+OR+出店)+when:30d"
            "&hl=ja&gl=JP&ceid=JP:ja"
        ),
        "area": ["全国"],
    },
]


def configure_collector():
    """Configure the shared, tested RSS parser for national discovery only."""
    collector.RSS_SOURCES = [dict(source) for source in NATIONAL_RSS_SOURCES]
    collector.HTML_SOURCES = []
    collector.OUTPUT_FILE = ROOT / "data" / "national_source_candidates.json"
    return collector


def main():
    configured = configure_collector()
    configured.main()
    print("全国候補収集は発見専用です。自動承認・自動公開は行いません。")


if __name__ == "__main__":
    main()
