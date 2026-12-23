"""Collect broad nationwide store-movement discovery candidates.

This is a discovery-only intake. It never approves or publishes records.
The existing regional collectors and their Yamaguchi behavior are untouched.
"""
from pathlib import Path
import sys
from urllib.parse import quote

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

import collect_rss as collector  # noqa: E402


def google_news_feed(name, query):
    return {
        "name": name,
        "url": (
            "https://news.google.com/rss/search?"
            f'q={quote(query, safe="()+")}&hl=ja&gl=JP&ceid=JP:ja'
        ),
        "area": ["全国"],
    }


# Generic nationwide queries find broad store-change coverage, but often return
# stories whose snippets omit the prefecture. These grouped queries deliberately
# include every prefecture name so local articles are more likely to expose a
# usable prefecture/municipality pair. They are discovery-only and do not imply
# that a prefecture mentioned in a story is the store's actual location.
PREFECTURE_GROUPS = [
    ["北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県"],
    ["埼玉県", "千葉県", "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県"],
    ["岐阜県", "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県"],
    ["鳥取県", "島根県", "岡山県", "広島県", "山口県", "徳島県", "香川県", "愛媛県", "高知県"],
    ["福岡県", "佐賀県", "長崎県", "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県"],
]


def regional_rss_feed(name, url, prefecture_area):
    """A vetted local publisher feed with an explicitly verified prefecture scope."""
    return {
        "name": name,
        "url": url,
        "area": [prefecture_area],
        "area_scope_verified": True,
    }


REGIONAL_RSS_SOURCES = [
    # The Yamaguchi regional collector already uses this exact working endpoint.
    regional_rss_feed(
        "山口宇部経済新聞（広域山口・宇部圏）",
        "https://yamaguchi.keizai.biz/rss.xml",
        "山口県内",
    ),
    # Local publishers with an editorially defined regional coverage area.
    # Their live HTTP status and entry counts are checked by the discovery run.
    regional_rss_feed(
        "シブヤ経済新聞（渋谷エリア）",
        "https://www.shibukei.com/rss.xml",
        "東京都内",
    ),
    regional_rss_feed(
        "名古屋情報通（名古屋市・近郊）",
        "https://jouhou.nagoya/feed/",
        "愛知県内",
    ),
    regional_rss_feed(
        "はまこれ横浜（横浜エリア）",
        "https://hamakore.yokohama/feed/",
        "神奈川県内",
    ),
    regional_rss_feed(
        "号外NET 守口・門真",
        "https://moriguchikadoma.goguynet.jp/feed/",
        "大阪府内",
    ),
    regional_rss_feed(
        "号外NET 吹田",
        "https://suita.goguynet.jp/feed/",
        "大阪府内",
    ),
    regional_rss_feed(
        "号外NET 上尾市・桶川市",
        "https://ageo-okegawa.goguynet.jp/feed/",
        "埼玉県内",
    ),
    regional_rss_feed(
        "号外NET 所沢市",
        "https://tokorozawa.goguynet.jp/feed/",
        "埼玉県内",
    ),
]

NATIONAL_HTML_SOURCES = [
    {
        "name": "はりまっぷ（兵庫県全域・新店情報）",
        "url": "https://harimap.com/",
        "area": ["兵庫県内"],
        "area_scope_verified": True,
        "allowed_domains": ["harimap.com"],
    },
    {
        "name": "葛飾つうしん（東京都葛飾区・開店閉店）",
        "url": "https://katsushika-tsushin.com/",
        "area": ["東京都内"],
        "area_scope_verified": True,
        "allowed_domains": ["katsushika-tsushin.com"],
        "exclude_paths": ["/openclosed/"],
    },
    {
        "name": "開店閉店.com（全国・地域別一覧）",
        "url": "https://kaiten-heiten.com/area-open/",
        "area": ["全国"],
        "allowed_domains": ["kaiten-heiten.com"],
        "exclude_paths": [
            "/area-open/",
            "/area-close/",
            "/kaiten-gyousyubetsu/",
            "/heiten-gyousyubetsu/",
        ],
    },
]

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
for index, prefectures in enumerate(PREFECTURE_GROUPS, start=1):
    prefecture_query = "(" + "+OR+".join(prefectures) + ")"
    store_change_query = "(新店+OR+新店舗+OR+開店+OR+オープン+OR+出店)"
    NATIONAL_RSS_SOURCES.append(
        google_news_feed(
            f"Google News 都道府県名付き店舗情報グループ{index}",
            f"{prefecture_query}+{store_change_query}+when:30d",
        )
    )


# Add only local publishers whose editorial coverage is explicitly regional.
# Their scope is used for prefecture-only routing when article location is absent.
NATIONAL_RSS_SOURCES.extend(dict(source) for source in REGIONAL_RSS_SOURCES)


def configure_collector():
    """Configure the shared, tested RSS parser for national discovery only."""
    collector.RSS_SOURCES = [dict(source) for source in NATIONAL_RSS_SOURCES]
    collector.HTML_SOURCES = [dict(source) for source in NATIONAL_HTML_SOURCES]
    collector.FETCH_ARTICLE_PAGES_ALWAYS = True
    collector.RSS_FETCH_RETRIES = 2
    collector.RSS_SOURCE_DELAY_SECONDS = 2.0
    # More page evidence reduces unclassified candidates whose RSS snippets omit location.
    # The national workflow has a 60-minute job limit; this remains a bounded request budget.
    collector.MAX_ARTICLE_PAGE_REQUESTS = 450
    collector.MAX_GOOGLE_NEWS_URL_RESOLUTIONS = 150
    collector.OUTPUT_FILE = ROOT / "data" / "national_source_candidates.json"
    return collector


def main():
    configured = configure_collector()
    configured.main()
    print("全国候補収集は発見専用です。自動承認・自動公開は行いません。")


if __name__ == "__main__":
    main()
