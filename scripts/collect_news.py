import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prefecture_config import load_config, get_default_prefecture
from prefecture_runtime import get_runtime_prefecture, get_data_file

DEFAULT_PREFECTURE = get_runtime_prefecture()
import re
import time
import hashlib
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.request import Request, urlopen
from urllib.parse import quote, urljoin, urlparse, urlunparse
from urllib.error import URLError, HTTPError


# ==================================================
# 基本設定
# ==================================================

SOURCES = [
    {
        "name": "山口県公式サイト",
        "url": "https://www.pref.yamaguchi.lg.jp/",
        "domain": "www.pref.yamaguchi.lg.jp",
    },
    {
        "name": "山口市公式サイト",
        "url": "https://www.city.yamaguchi.lg.jp/",
        "domain": "www.city.yamaguchi.lg.jp",
    },
    {
        "name": "シーモール下関公式・新店情報",
        "url": "https://www.seamall.jp/info/new-shop/",
        "domain": "www.seamall.jp",
        "kind": "shop_listing",
        # シーモール公式アクセスページ記載の所在地。
        "default_address": "山口県下関市竹崎町4-4-8",
    },
    {
        "name": "ゆめタウン宇部公式・ショップ一覧",
        "url": "https://www.izumi.jp/tenpo/ube/shop",
        "domain": "www.izumi.jp",
        "kind": "shop_listing",
        "facility_name": "ゆめタウン宇部",
        "default_area": "宇部市",
        "default_address": "山口県宇部市黒石北3丁目4-1",
    },
    {
        "name": "イオンタウン防府公式",
        "url": "https://www.aeontown.co.jp/hofu/",
        "domain": "www.aeontown.co.jp",
        "default_area": "防府市",
    },
    {
        "name": "おのだサンパーク公式・新店情報",
        "url": "https://www.sunpark.co.jp/",
        "domain": "www.sunpark.co.jp",
        "default_area": "山陽小野田市",
    },
    {
        "name": "徳山デッキ公式・店舗オープン情報",
        "url": "https://tokuyamadeck.com/",
        "domain": "tokuyamadeck.com",
        "default_area": "周南市",
        # 徳山デッキ公式アクセスページ記載の施設所在地。
        # 施設内テナントの所在地補完にのみ使用する。
        "default_address": "山口県周南市銀座1丁目31番地",
    },
    {
        "name": "星プラザ公式",
        "url": "https://www.hoshiplaza.co.jp/",
        "domain": "www.hoshiplaza.co.jp",
        "default_area": "下松市",
    },
]

# Non-default prefectures use only explicitly enabled, configured first-party sources.
# Yamaguchi retains its established source list unchanged.
if DEFAULT_PREFECTURE["id"] != load_config()["default_prefecture"]:
    SOURCES = [
        {
            "name": source["name"],
            "url": source["url"],
            "domain": source["domain"],
            **({"default_area": source["default_municipality"]} if source.get("default_municipality") else {}),
            **({"default_address": source["facility_address"]} if source.get("facility_address") else {}),
        }
        for source in DEFAULT_PREFECTURE.get("sources", [])
        if (
            source.get("usage") == "candidate_discovery"
            and (
                source.get("enabled")
                or (DEFAULT_PREFECTURE.get("review_only_mode") and source.get("review_only_enabled"))
            )
        )
    ]

MAX_PAGES_PER_SOURCE = 30
MAX_ARTICLE_CHECKS_PER_SOURCE = 80
MAX_HTML_BYTES = 2_000_000
MAX_BODY_CHARS = 5000
REQUEST_DELAY = 0.3

OUTPUT_FILE = str(get_data_file("source_checks.json", DEFAULT_PREFECTURE))

JAPAN_AREAS = [
    "山口市",
    "下関市",
    "宇部市",
    "萩市",
    "防府市",
    "下松市",
    "岩国市",
    "光市",
    "長門市",
    "柳井市",
    "美祢市",
    "周南市",
    "山陽小野田市",
    "大島郡周防大島町",
    "周防大島町",
    "玖珂郡和木町",
    "和木町",
    "熊毛郡上関町",
    "上関町",
    "熊毛郡田布施町",
    "田布施町",
    "熊毛郡平生町",
    "平生町",
    "阿武郡阿武町",
    "阿武町",
]
if DEFAULT_PREFECTURE["id"] != load_config()["default_prefecture"]:
    JAPAN_AREAS = list(DEFAULT_PREFECTURE.get("municipalities", []))


KEYWORD_GROUPS = {
    "新店・開店": [
        "新店", "新規開店", "新規オープン",
        "オープン", "開店", "出店", "開業",
    ],
    "閉店": [
        "閉店", "営業終了", "営業を終了", "閉業", "最終営業日",
    ],
    "移転": [
        "移転", "店舗移転", "移転オープン", "移転のお知らせ", "移転しました",
    ],
    "リニューアル": [
        "リニューアル", "改装オープン",
        "リニューアルオープン", "改装", "営業再開",
    ],
}

# 探索対象にするリンクの目印
PRIORITY_WORDS = [
    "news", "notice", "topics", "release",
    "oshirase", "koho", "お知らせ", "新着",
    "報道", "press", "event", "event-info", "information", "search", "news",
]

# 公開日として扱う可能性のあるメタ情報
PUBLISHED_META_NAMES = {
    "article:published_time",
    "datepublished",
    "publishdate",
    "pubdate",
    "date",
}

SKIP_TAGS = {
    "script",
    "style",
    "noscript",
    "svg",
    "nav",
    "header",
    "footer",
    "aside",
    "form",
}


# ==================================================
# HTML解析
# ==================================================

class PageParser(HTMLParser):
    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img",
        "input", "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self):
        super().__init__()
        self.links = []
        self.current_href = None
        self.current_text = []
        self.title_parts = []
        self.meta_dates = []
        self.text_parts = []
        self.article_parts = []
        self.press_body_parts = []
        self.tag_stack = []
        self.in_title = False
        self.in_jsonld_script = False
        self.jsonld_parts = []

    def _is_skipping(self):
        return any(item["skip"] for item in self.tag_stack)

    def _inside(self, key):
        return any(item[key] for item in self.tag_stack)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        parent_skip = self._is_skipping()
        parent_press = self._inside("in_press")
        parent_article = self._inside("in_article")
        is_press = parent_press or (
            tag == "div" and attrs.get("id") == "press_main_body"
        )
        is_article = parent_article or tag in ("main", "article")
        skip = parent_skip or tag in SKIP_TAGS

        if tag == "script" and (attrs.get("type") or "").strip().lower().split(";")[0] == "application/ld+json":
            self.in_jsonld_script = True
            self.jsonld_parts = []

        if tag == "meta":
            name = (
                attrs.get("property")
                or attrs.get("name")
                or attrs.get("itemprop")
                or ""
            ).strip().lower()
            content = (attrs.get("content") or "").strip()
            if content and name in PUBLISHED_META_NAMES:
                self.meta_dates.append({
                    "name": name,
                    "value": content,
                })

        # Schema.org datePublished is explicit publication metadata.
        # Do not treat arbitrary time[datetime] values (e.g. opening dates) as publication dates.
        if tag == "time" and (attrs.get("itemprop") or "").strip().lower() == "datepublished":
            value = (attrs.get("datetime") or "").strip()
            if value:
                self.meta_dates.append({
                    "name": "datepublished",
                    "value": value,
                })

        if not skip:
            if tag == "title":
                self.in_title = True
            if tag == "a":
                self.current_href = attrs.get("href")
                self.current_text = []

        if tag not in self.VOID_TAGS:
            self.tag_stack.append({
                "tag": tag,
                "skip": skip,
                "in_press": is_press,
                "in_article": is_article,
            })

    def handle_endtag(self, tag):
        if tag == "script" and self.in_jsonld_script:
            raw_jsonld = "".join(self.jsonld_parts).strip()
            self.in_jsonld_script = False
            self.jsonld_parts = []
            if raw_jsonld:
                try:
                    payload = json.loads(raw_jsonld)
                except (TypeError, ValueError):
                    payload = None

                def collect_date_published(value):
                    found = []
                    if isinstance(value, dict):
                        for key, child in value.items():
                            if key == "datePublished" and isinstance(child, (str, int, float)):
                                text_value = clean_text(child)
                                if text_value:
                                    found.append(text_value)
                            else:
                                found.extend(collect_date_published(child))
                    elif isinstance(value, list):
                        for child in value:
                            found.extend(collect_date_published(child))
                    return found

                for published_value in collect_date_published(payload):
                    self.meta_dates.append({
                        "name": "datepublished",
                        "value": published_value,
                    })

        for index in range(len(self.tag_stack) - 1, -1, -1):
            if self.tag_stack[index]["tag"] == tag:
                del self.tag_stack[index:]
                break

        if tag == "title":
            self.in_title = False

        if tag == "a" and self.current_href:
            title = re.sub(
                r"\s+",
                " ",
                " ".join(self.current_text),
            ).strip()
            if title:
                self.links.append({
                    "title": title,
                    "url": self.current_href,
                })
            self.current_href = None
            self.current_text = []

    def handle_data(self, data):
        if self.in_jsonld_script:
            self.jsonld_parts.append(data)
            return

        if self._is_skipping():
            return

        text = re.sub(r"\s+", " ", data).strip()
        if not text:
            return

        self.text_parts.append(text)

        if self._inside("in_press"):
            self.press_body_parts.append(text)

        if self._inside("in_article"):
            self.article_parts.append(text)

        if self.in_title:
            self.title_parts.append(text)

        if self.current_href:
            self.current_text.append(text)


def clean_text(value):
    return re.sub(
        r"\s+",
        " ",
        str(value or ""),
    ).strip()


def normalize_url(base, href):
    if not href:
        return ""

    url = urljoin(base, href)
    parsed = urlparse(url)

    if parsed.scheme not in ("http", "https"):
        return ""

    if parsed.netloc.lower() != urlparse(base).netloc.lower():
        return ""

    if parsed.path.lower().endswith((
        ".pdf", ".jpg", ".jpeg", ".png",
        ".gif", ".zip", ".xlsx", ".xls",
        ".docx", ".doc", ".pptx", ".ppt",
    )):
        return ""

    # フラグメントを除去し、URL末尾の不要な差を抑える
    return urlunparse((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path or "/",
        parsed.params,
        parsed.query,
        "",
    ))


def is_same_domain(url, domain):
    return urlparse(url).netloc.lower() == domain.lower()

def extract_shop_listing_entries(text_parts, facility_name, area):
    """商業施設の公式新店一覧から、年付きの店舗名と開店日を抽出する。"""
    text = clean_text(" ".join(text_parts))
    date_pattern = re.compile(
        r"((?:20\d{2}|\d{2})年\d{1,2}月\d{1,2}日)"
        r"(?:[（(][^）)]*[）)])?\s*オープン(?:予定)?"
    )
    matches = list(date_pattern.finditer(text))
    entries = []

    for index, match in enumerate(matches):
        segment_start = matches[index - 1].end() if index > 0 else 0
        segment_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        segment = text[segment_start:segment_end]
        after_date = text[match.end():segment_end]

        # シーモール型: 日付の後に「店名:」が続く形式。
        name_match = re.search(
            r"店名\s*[:：]?\s*(.+?)\s*(?=(?:業種|場所|電話番号|住所|営業時間|定休日|公式サイト|URL|アクセス|$))",
            after_date,
        )
        if name_match:
            store_name = clean_text(name_match.group(1)).strip(" ・|】〗")
        else:
            # ゆめタウン型: 「〖27年1月14日(木)オープン予定〗西松屋」の形式。
            name_match = re.search(
                r"^\s*[】〗\]]\s*([^\s【〖】〗]+)",
                after_date,
            )
            if not name_match:
                continue
            store_name = clean_text(name_match.group(1)).strip(" ・|】〗")

        if not store_name or len(store_name) > 80:
            continue

        industry_match = re.search(
            r"業種\s*[:：]?\s*(.+?)\s*(?=(?:場所|電話番号|住所|営業時間|定休日|公式サイト|URL|アクセス|$))",
            segment,
        )
        location_match = re.search(
            r"場所\s*[:：]?\s*((?:地下)?[1-9]階|屋上|本館|別館)|(?<!\d)([1-9])F(?![A-Za-z])",
            segment,
        )
        industry = clean_text(industry_match.group(1)) if industry_match else ""
        floor = clean_text(
            location_match.group(1) or (
                location_match.group(2) + "F"
                if location_match and location_match.group(2) else ""
            )
        ) if location_match else ""

        non_retail_terms = [
            "ハローワーク", "公共職業安定所",
            "就労移行支援", "障害福祉サービス",
            "LITALICOワークス", "就労支援",
        ]
        if any(term in store_name + " " + industry for term in non_retail_terms):
            continue

        entries.append({
            "store_name": store_name,
            "opening_date": match.group(1),
            "facility_name": facility_name,
            "area": area,
            "industry": industry,
            "floor": floor,
        })

    return entries


def shop_listing_opening_status(opening_date, today=None):
    """Translate an exact official listing date into completed/planned wording."""
    value = clean_text(opening_date)
    match = re.search(r"(?P<year>20\d{2}|\d{2})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日", value)
    if not match:
        return "オープン日を確認中です。"
    year = int(match.group("year"))
    if year < 100:
        year += 2000
    try:
        event_day = datetime(year, int(match.group("month")), int(match.group("day"))).date()
    except ValueError:
        return "オープン日を確認中です。"
    if today is None:
        today = datetime.now(timezone.utc).astimezone(
            timezone(timedelta(hours=9))
        ).date()
    return "オープンしました。" if event_day <= today else "オープン予定です。"


def is_article_url(url):
    """対応する公式サイトの個別記事URLを判定する。"""
    path = urlparse(url).path.lower()
    return bool(
        re.search(r"/press/\d+\.html$", path)
        or re.search(r"/site/topics/\d+\.html$", path)
        or re.search(r"/information/detail/$", path)
        or re.search(r"/information/[^/]+/?$", path)
        or re.search(r"/(?:sp/)?news/detail\.html$", path)
        or re.search(r"/search/detail\.html$", path)
    )


def encode_url_for_request(url):
    """urllib.request が扱えるよう、日本語を含むURLをUTF-8パーセントエンコードする。"""
    return quote(
        url,
        safe=":/?&=#%+;,@!
        headers={
            "User-Agent": (
                "Mozilla/5.0 "
                "(compatible; YamaguchiLocalUpdate/2.1)"
            )
        },
    )

    last_error = None
    for attempt in range(2):
        try:
            with urlopen(request, timeout=20) as response:
                content_type = response.headers.get(
                    "Content-Type",
                    "",
                )

                if "html" not in content_type.lower():
                    return ""

                raw = response.read(MAX_HTML_BYTES)

                charset_match = re.search(
                    r"charset=([^\s;]+)",
                    content_type,
                    flags=re.IGNORECASE,
                )

                charset = (
                    charset_match.group(1).strip("\"\'")
                    if charset_match
                    else "utf-8"
                )

                try:
                    return raw.decode(
                        charset,
                        errors="replace",
                    )
                except LookupError:
                    return raw.decode(
                        "utf-8",
                        errors="replace",
                    )
        except (URLError, TimeoutError, OSError) as error:
            last_error = error
            if attempt == 0:
                print("一時的な取得失敗、再試行:", url, str(error)[:120])
                time.sleep(1)

    raise last_error

def extract_page_text(parser):
    """
    山口県のプレスリリース本文を優先し、
    見つからない場合は main/article、通常テキストの順で使用する。
    """
    press_text = clean_text(" ".join(parser.press_body_parts))
    article_text = clean_text(" ".join(parser.article_parts))
    full_text = clean_text(" ".join(parser.text_parts))

    if len(press_text) >= 100:
        return press_text[:MAX_BODY_CHARS]

    if len(article_text) >= 100:
        return article_text[:MAX_BODY_CHARS]

    return full_text[:MAX_BODY_CHARS]

def classify_text(title, body=""):
    """
    店舗の新規開店・閉店・移転・改装だけを抽出する。
    本文だけで候補にする場合は、店舗語と実際の動作表現を厳格に確認する。
    """

    title = clean_text(title)
    body = clean_text(body)
    combined = title + " " + body

    navigation_words = [
        "カレンダーで探す", "情報一覧", "記事一覧",
        "店舗一覧", "開店一覧", "閉店一覧",
        "検索結果", "カテゴリ一覧", "サイトマップ",
    ]
    if any(word in title for word in navigation_words):
        return [], "一覧・ナビ除外"

    # 行政発表・表敬訪問・任命などは店舗の開閉店情報ではない。
    administrative_title_words = [
        "委嘱", "表敬訪問", "キャンペーン", "アンバサダー",
        "任命", "就任", "激励会", "贈呈", "寄贈",
        "感謝状", "設立報告", "訪問されました",
    ]
    if any(word in title for word in administrative_title_words):
        return [], "行政活動・表敬訪問除外"

    non_shop_facility_words = [
        "公園", "郷土館", "資料館", "博物館", "美術館",
        "ミュージアム", "道の駅", "交流スペース",
        "子育て支援センター", "地域包括支援センター",
        "福祉センター", "ハローワーク", "公共職業安定所",
        "就労移行支援", "障害福祉サービス",
        "ホテル", "旅館", "宿泊施設", "民泊", "ゲストハウス",
    ]
    explicit_shop_words = [
        "店舗", "売店", "テナント", "カフェ", "飲食店",
        "レストラン", "ショップ", "専門店",
    ]
    if (
        any(word in title for word in non_shop_facility_words)
        and not any(word in title for word in explicit_shop_words)
    ):
        return [], "公共・文化施設除外"

    business_words = [
        "店舗", "飲食店", "商業施設", "テナント",
        "カフェ", "喫茶", "レストラン", "美容室", "理容室",
        "サロン", "ジム", "フィットネス", "スタジオ",
        "専門店", "ショップ", "スーパー", "ドラッグストア",
        "書店", "薬局", "コンビニ", "百貨店", "ショッピング",
        "モール", "売場", "小売", "物販",
    ]
    event_words = [
        "イベント", "開催", "フェア", "祭り", "マルシェ",
        "講座", "体験会", "研修会", "審議会", "会議",
        "大会", "式典", "表彰", "募集", "オープンキャンパス",
        "ワークショップ", "説明会", "講演会",
    ]
    strong_movement_words = [
        "新店", "新規開店", "新規オープン", "閉店",
        "営業終了", "営業を終了", "閉業", "廃業", "最終営業日", "店舗移転", "移転",
        "リニューアルオープン", "改装オープン",
    ]

    title_has_business = any(word in title for word in business_words)
    strong_movement = any(word in title for word in strong_movement_words)
    event_context = any(word in title for word in event_words)

    campaign_words = ["セール", "記念イベント", "キャンペーン", "フェア", "開催"]
    if any(word in title for word in campaign_words) and not any(
        phrase in title for phrase in ("閉店のお知らせ", "営業終了のお知らせ", "移転のお知らせ", "新店オープン")
    ):
        return [], "販促・イベント除外"
    if event_context and not strong_movement:
        return [], "イベント除外"

    categories = []
    if any(word in title for word in ["閉店", "営業終了", "営業を終了", "閉業", "廃業", "最終営業日"]):
        categories.append("閉店")

    title_has_store_suffix = bool(re.search(r"[一-龥ぁ-んァ-ヶA-Za-z0-9ー・〇０-９]{2,}店", title))
    if any(word in title for word in ["移転", "店舗移転"]):
        if title_has_business or title_has_store_suffix or "店舗移転" in title:
            categories.append("移転")

    if any(word in title for word in [
        "リニューアル", "改装オープン",
        "リニューアルオープン", "改装",
    ]):
        if title_has_business or "リニューアルオープン" in title:
            categories.append("リニューアル")

    explicit_new_store = bool(re.search(
        r"新店(?:オープン|開店|が|を|、|「|『|：|:)",
        title,
    ))
    english_new_open = bool(
        re.search(r"\b(?:NEW\s+)?OPEN\b", title, flags=re.IGNORECASE)
        and ("新店" in title or "NEW" in title.upper())
    )
    if explicit_new_store or english_new_open or any(word in title for word in [
        "新規開店", "新規オープン",
        "オープン", "開店", "出店", "開業",
    ]):
        explicit_opening = (
            explicit_new_store
            or english_new_open
            or any(word in title for word in ["新規開店", "新規オープン"])
        )
        if (
            (explicit_opening or title_has_business)
            and "リニューアル" not in categories
        ):
            categories.append("新店・開店")

    # 地域名と店舗の動きがタイトルに明記されている場合は、
    # 店名に業種語がなくても「要確認候補」として拾う。
    # 例:「ケーズデンキ山口店オープン」「サイゼリヤ...山陽小野田市...オープン」
    local_context = any(area in combined for area in JAPAN_AREAS) or "山口県内" in combined
    if not categories and local_context:
        title_has_shop_name = bool(re.search(
            r"(?:[一-龥ぁ-んァ-ヶA-Za-z0-9ー・]{2,}(?:店|店舗)|県内初(?:出店|進出))",
            title,
        ))
        if title_has_shop_name:
            if any(word in title for word in ["閉店", "営業終了", "営業を終了", "閉業", "廃業"]):
                categories.append("閉店")
            elif any(word in title for word in ["移転", "移転オープン"]):
                categories.append("移転")
            elif any(word in title for word in ["リニューアル", "改装オープン"]):
                categories.append("リニューアル")
            elif any(word in title for word in ["オープン", "開店", "開業", "出店", "進出"]):
                categories.append("新店・開店")
        if categories:
            return list(dict.fromkeys(categories)), "地域・店舗名・動向／要確認"

    # 本文のみで候補にする場合は、汎用語「店」「市場」では判定しない。
    # 「店舗がオープンしました」など、実際の動作が完了・予定した表現を要求する。
    if not categories and body:
        body_business_words = [
            "店舗", "飲食店", "商業施設", "テナント",
            "カフェ", "喫茶", "レストラン", "美容室", "理容室",
            "サロン", "ジム", "フィットネス", "スタジオ",
            "専門店", "ショップ", "スーパー", "ドラッグストア",
            "書店", "薬局", "コンビニ", "百貨店", "モール",
        ]
        body_patterns = [
            ("閉店", r"(?:閉店|営業終了|営業を終了|閉業|廃業)(?:しました|します|することになりました|いたします|する予定です|予定です|へ)"),
            ("移転", r"(?:移転|移転オープン)(?:しました|します|することになりました|する予定です|予定です)"),
            ("リニューアル", r"(?:リニューアルオープン|改装オープン)(?:しました|します|する予定です|予定です)"),
            ("新店・開店", r"(?:オープン|開店|開業|出店|営業開始|営業を開始|開設)(?:しました|します|いたしました|いたします|する予定です|予定です|予定|へ)"),
        ]
        body_sentences = [
            clean_text(part)
            for part in re.split(r"[。.!?！？\n]+", body)
            if clean_text(part)
        ]
        for sentence in body_sentences:
            if not any(word in sentence for word in body_business_words):
                continue
            for category, pattern in body_patterns:
                if re.search(pattern, sentence):
                    categories.append(category)
                    break
            if categories:
                break

        if categories:
            return list(dict.fromkeys(categories)), "本文・要確認"

    if categories:
        return list(dict.fromkeys(categories)), "タイトル"

    return [], "分類要確認"

def extract_store_name_from_body(text):
    """記事本文の引用符付き店舗名を抽出する。"""
    text = clean_text(text)
    quote_pairs = [("「", "」"), ("『", "』")]
    movement_words = ("オープン", "営業を開始")
    for opening_quote, closing_quote in quote_pairs:
        start = 0
        while True:
            left = text.find(opening_quote, start)
            if left < 0:
                break
            right = text.find(closing_quote, left + 1)
            if right < 0:
                break
            name = clean_text(text[left + 1:right])
            tail = text[right + 1:right + 30]
            if 2 <= len(name) <= 60 and (
                tail.lstrip().startswith(("が", "は"))
                and any(word in tail for word in movement_words)
            ):
                return name
            start = right + 1
    return ""


def build_candidate_title(title, body, source_name):
    title = clean_text(title)
    store_name = extract_store_name_from_body(body)
    if store_name and "店舗オープン情報" in title:
        return f"新店オープン：{store_name}（{source_name}）"
    if store_name and "リフレッシュオープン" in title:
        return f"リニューアルオープン：{store_name}（{source_name}）"
    return title


def extract_opening_date(text):
    """同一文内で開店表現と結びついた日付だけを抽出する。"""
    text = clean_text(text)
    sentences = re.split(r"(?<=[。！？])", text)
    date_pattern = re.compile(
        r"(?<!\d)((?:20\d{2}|\d{2})年\d{1,2}月\d{1,2}日)"
        r"(?:[（(][月火水木金土日](?:曜)?[）)])?"
    )
    movement_pattern = re.compile(
        r"(?:オープン(?!情報)|開店しました|開店します|営業開始|営業を開始|New\s+Open|新規オープン)",
        flags=re.IGNORECASE,
    )
    for sentence in sentences:
        if not movement_pattern.search(sentence):
            continue
        match = date_pattern.search(sentence)
        if not match:
            continue
        date_text = match.group(1)
        year_match = re.match(r"(20\d{2}|\d{2})年", date_text)
        year = int(year_match.group(1))
        if year < 100:
            year += 2000
            date_text = re.sub(r"^\d{2}年", f"{year}年", date_text)
        return date_text
    return ""


def extract_published_date(parser, body):
    """
    公開日として明示されたメタ情報を優先。
    本文中で最初に見つかった日付は公開日と断定しない。
    """

    for item in parser.meta_dates:
        value = clean_text(item.get("value"))

        if value:
            return value, "メタ情報"

    # 本文の日付は公開日と断定できないため空欄にする
    return "", "日付確認が必要"


def extract_area(text):
    text = clean_text(text)

    found = []

    for area in JAPAN_AREAS:
        if area in text and area not in found:
            found.append(area)

    return found


def resolve_area(text, default_area=""):
    """記事本文に地域があれば優先し、公式施設の所在地は補完情報として使う。"""
    areas = extract_area(text)
    return areas if areas else ([default_area] if default_area else [])


def is_relevant_page(title, body):
    categories, basis = classify_text(
        title,
        body,
    )

    return categories, basis


# ==================================================
# 候補ページの取得
# ==================================================

def inspect_candidate(
    target_url,
    link_title,
    source_name,
    source_page,
    default_area="",
    default_address="",
    audit_log=None,
):
    article_title = clean_text(link_title)
    body = ""
    published_date = ""
    date_basis = "日付確認が必要"
    status = "未確認・公開禁止"

    try:
        html = fetch_page(target_url)

        if not html:
            if audit_log is not None:
                audit_log.append({
                    "title": article_title,
                    "url": target_url,
                    "source_name": source_name,
                    "result": "取得不可",
                    "reason": "HTML本文を取得できませんでした",
                })
            return None

        parser = PageParser()
        parser.feed(html)
        article_title = (
            clean_text(" ".join(parser.title_parts))
            or article_title
        )

        body = extract_page_text(parser)
        # 公式商業施設の個別テナント記事に限り、施設公式アクセス情報の住所を補完する。
        # テナントが施設内にあることは当該施設の公式記事本文で確認できる場合のみ使用。
        if default_address and default_address not in body:
            body = clean_text(f"{body} 施設所在地（公式アクセス情報）: {default_address}")
        published_date, date_basis = (
            extract_published_date(parser, body)
        )
        article_title = build_candidate_title(
            article_title,
            body,
            source_name,
        )

        categories, category_basis = classify_text(
            article_title,
            body,
        )

        if not categories:
            if audit_log is not None:
                audit_log.append({
                    "title": article_title,
                    "url": target_url,
                    "source_name": source_name,
                    "result": "除外",
                    "reason": category_basis,
                })
            return None

        if audit_log is not None:
            audit_log.append({
                "title": article_title,
                "url": target_url,
                "source_name": source_name,
                "result": "候補",
                "reason": category_basis,
                "category": categories,
            })

        area = resolve_area(
            article_title + " " + body,
            default_area,
        )

        item_id = hashlib.sha256(
            target_url.encode("utf-8")
        ).hexdigest()[:16]

        return {
            "id": item_id,
            "title": article_title,
            "url": target_url,
            "source_name": source_name,
            "source_page": source_page,
            "category": categories,
            "category_basis": category_basis,
            "published_date": published_date,
            "date_basis": date_basis,
            "opening_date": extract_opening_date(article_title + " " + body),
            "opening_date_basis": "本文・見出し記載／要確認",
            "area": area,
            "body_excerpt": body[:1000],
            "checked_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "status": status,
        }

    except (
        URLError,
        HTTPError,
        TimeoutError,
        ValueError,
        OSError,
    ) as error:
        print(
            "候補取得失敗:",
            target_url,
            str(error)[:120],
        )
        if audit_log is not None:
            audit_log.append({
                "title": article_title,
                "url": target_url,
                "source_name": source_name,
                "result": "取得失敗",
                "reason": str(error)[:180],
            })

        return None


# ==================================================
# メイン処理
# ==================================================

def main():
    os.makedirs(os.path.dirname(OUTPUT_FILE) or "data", exist_ok=True)

    checked_at = datetime.now(
        timezone.utc
    ).isoformat()

    source_checks = []
    candidates = []
    scanned_pages = []
    article_audit = []
    inspected_article_urls = set()

    for source in SOURCES:
        print("調査開始:", source["name"])

        result = {
            "name": source["name"],
            "url": source["url"],
            "checked_at": checked_at,
            "status": "check_needed",
            "pages_scanned": 0,
            "fetch_errors": [],
            "note": "",
        }

        queue = [source["url"]]
        visited = set()
        queued = {source["url"]}
        successful_pages = 0
        article_checks = 0

        while queue and len(visited) < MAX_PAGES_PER_SOURCE:
            current_url = queue.pop(0)
            queued.discard(current_url)

            if current_url in visited:
                continue

            if not is_same_domain(
                current_url,
                source["domain"],
            ):
                continue

            visited.add(current_url)

            try:
                html = fetch_page(current_url)

                if not html:
                    continue

                successful_pages += 1
                parser = PageParser()
                parser.feed(html)

                page_title = clean_text(
                    " ".join(parser.title_parts)
                )

                page_text = extract_page_text(parser)
                page_published_date, page_date_basis = extract_published_date(
                    parser, page_text
                )

                scanned_pages.append({
                    "published_date": page_published_date,
                    "date_basis": page_date_basis,
                    "source_name": source["name"],
                    "title": page_title,
                    "url": current_url,
                    "checked_at": checked_at,
                })

                if source.get("kind") == "shop_listing":
                    entries = extract_shop_listing_entries(
                        parser.text_parts,
                        facility_name=source.get("facility_name", source["name"].replace("公式・新店情報", "").replace("公式・ショップ一覧", "")),
                        area=source.get("default_area", ""),
                    )
                    for entry in entries:
                        title = (
                            f"{entry['store_name']}（{entry['facility_name']}）"
                            f"{entry['opening_date']}オープン"
                        )
                        item_id = hashlib.sha256(
                            f"{current_url}|{entry['store_name']}|{entry['opening_date']}".encode("utf-8")
                        ).hexdigest()[:16]
                        body_parts = [
                            f"店名「{entry['store_name']}」は"
                            f"{entry['opening_date']}に"
                            f"{shop_listing_opening_status(entry['opening_date'])}",
                            f"施設名: {entry['facility_name']}",
                        ]
                        if entry.get("industry"):
                            body_parts.append(f"業種: {entry['industry']}")
                        if entry.get("floor"):
                            body_parts.append(f"場所: {entry['floor']}")
                        facility_address = clean_text(source.get("default_address", ""))
                        if facility_address:
                            body_parts.append(f"施設所在地（公式アクセス情報）: {facility_address}")
                        candidate = {
                            "id": item_id,
                            "title": title,
                            "url": current_url,
                            "source_name": source["name"],
                            "source_page": current_url,
                            "category": ["新店・開店"],
                            "category_basis": "商業施設公式・新店一覧／要確認",
                            "published_date": page_published_date,
                            "date_basis": (
                                f"公式施設の掲載ページの公開日メタ情報（{page_date_basis}）。"
                                "開店日とは区別"
                                if page_published_date else
                                "公式施設の現行新店一覧を確認。掲載ページの公開日メタ情報なし。開店日とは区別"
                            ),
                            "opening_date": entry["opening_date"],
                            "store_name": entry["store_name"],
                            "facility_name": entry["facility_name"],
                            "source_record_type": "official_shop_listing",
                            "source_checked_at": checked_at,
                            "area": entry["area"],
                            "industry": entry.get("industry", ""),
                            "floor": entry.get("floor", ""),
                            "facility_address": facility_address,
                            "body_excerpt": clean_text("。".join(body_parts)),
                            "checked_at": checked_at,
                            "status": "未確認・公開禁止",
                        }
                        candidates.append(candidate)
                        article_audit.append({
                            "title": title,
                            "url": current_url,
                            "source_name": source["name"],
                            "result": "候補",
                            "reason": "商業施設公式・新店一覧／要確認",
                            "category": ["新店・開店"],
                            "opening_date": entry["opening_date"],
                        })
                    if entries:
                        print("施設公式の新店掲載:", len(entries))
                    continue

                for link in parser.links:
                    title = clean_text(link["title"])

                    target_url = normalize_url(
                        current_url,
                        link["url"],
                    )

                    if not title or not target_url:
                        continue

                    if not is_same_domain(
                        target_url,
                        source["domain"],
                    ):
                        continue

                    path = urlparse(
                        target_url
                    ).path.lower()

                    should_follow = any(
                        word in path
                        for word in PRIORITY_WORDS
                    )

                    if (
                        should_follow
                        and target_url not in visited
                        and target_url not in queued
                        and len(visited) + len(queue)
                        < MAX_PAGES_PER_SOURCE
                    ):
                        queue.append(target_url)
                        queued.add(target_url)

                    categories, basis = classify_text(
                        title,
                        "",
                    )

                    # 見出しだけでは判定できない記事もあるため、
                    # 公式サイトの個別記事URLは本文を確認する。
                    # 一覧・検索ページを大量取得しないよう上限を設ける。
                    check_article_body = (
                        is_article_url(target_url)
                        and article_checks < MAX_ARTICLE_CHECKS_PER_SOURCE
                    )
                    if not categories and not check_article_body:
                        continue

                    # 同じ記事が複数の一覧ページに掲載されていても、
                    # 本文取得・監査ログはURLごとに1回だけ行う。
                    if target_url in inspected_article_urls:
                        continue
                    inspected_article_urls.add(target_url)

                    if check_article_body:
                        article_checks += 1

                    candidate = inspect_candidate(
                        target_url=target_url,
                        link_title=title,
                        source_name=source["name"],
                        source_page=current_url,
                        default_area=source.get("default_area", ""),
                        default_address=source.get("default_address", ""),
                        audit_log=article_audit,
                    )

                    if candidate:
                        candidates.append(candidate)

                    time.sleep(REQUEST_DELAY)

                time.sleep(REQUEST_DELAY)

            except (
                URLError,
                HTTPError,
                TimeoutError,
                ValueError,
                OSError,
            ) as error:
                error_record = {
                    "url": current_url,
                    "error": str(error)[:180],
                }
                result["fetch_errors"].append(error_record)
                print(
                    "取得失敗:",
                    current_url,
                    str(error)[:150],
                )

        result["pages_scanned"] = successful_pages

        if successful_pages and result["fetch_errors"]:
            result["status"] = "partial"
        elif successful_pages:
            result["status"] = "reachable"
        else:
            result["status"] = "check_needed"

        result["note"] = (
            "成功ページ数と取得失敗を分けて記録。"
            "一時的な通信・SSLエラーは1回再試行。"
            "公開日は明示的なメタ情報を優先。"
            "公開前に元記事を確認してください。"
        )

        source_checks.append(result)

    # URL単位で重複を整理
    unique = {}

    for item in candidates:
        dedup_key = item.get("id") or item["url"]

        if dedup_key not in unique:
            unique[dedup_key] = item
            continue

        existing = unique[dedup_key]

        if (
            len(item.get("body_excerpt", ""))
            > len(existing.get("body_excerpt", ""))
        ):
            unique[dedup_key] = item

    output = {
        "generated_at": checked_at,
        "area": DEFAULT_PREFECTURE["name"],
        "prefecture": DEFAULT_PREFECTURE["id"],
        "purpose": (
            "公式サイトから記事候補を抽出し、"
            "本文・公開日候補・分類・地域を記録"
        ),
        "note": (
            "公開日が明示されたメタ情報を優先します。"
            "本文内の日付を公開日と断定しません。"
            "地域を判定できない場合は空欄です。"
            "すべて未確認のため、自動公開しません。"
        ),
        "sources": source_checks,
        "scanned_pages": scanned_pages,
        "article_audit": article_audit,
        "article_audit_count": len(article_audit),
        "article_audit_unique_urls": len({
            item.get("url") for item in article_audit
            if item.get("url")
        }),
        "candidates": list(unique.values()),
    }

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            output,
            file,
            ensure_ascii=False,
            indent=2,
        )

    print("確認した情報源:", len(source_checks))
    print("調査したページ:", len(scanned_pages))
    print("記事候補:", len(unique))
    print("保存先:", OUTPUT_FILE)

    for item in unique.values():
        print(
            "-",
            item["category"],
            item["area"],
            item["title"],
            item["url"],
        )


if __name__ == "__main__":
    main()()*-._~",
        encoding="utf-8",
        errors="strict",
    )


def fetch_page(url):
    request_url = encode_url_for_request(url)
    request = Request(
        request_url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 "
                "(compatible; YamaguchiLocalUpdate/2.1)"
            )
        },
    )

    last_error = None
    for attempt in range(2):
        try:
            with urlopen(request, timeout=20) as response:
                content_type = response.headers.get(
                    "Content-Type",
                    "",
                )

                if "html" not in content_type.lower():
                    return ""

                raw = response.read(MAX_HTML_BYTES)

                charset_match = re.search(
                    r"charset=([^\s;]+)",
                    content_type,
                    flags=re.IGNORECASE,
                )

                charset = (
                    charset_match.group(1).strip("\"\'")
                    if charset_match
                    else "utf-8"
                )

                try:
                    return raw.decode(
                        charset,
                        errors="replace",
                    )
                except LookupError:
                    return raw.decode(
                        "utf-8",
                        errors="replace",
                    )
        except (URLError, TimeoutError, OSError) as error:
            last_error = error
            if attempt == 0:
                print("一時的な取得失敗、再試行:", url, str(error)[:120])
                time.sleep(1)

    raise last_error

def extract_page_text(parser):
    """
    山口県のプレスリリース本文を優先し、
    見つからない場合は main/article、通常テキストの順で使用する。
    """
    press_text = clean_text(" ".join(parser.press_body_parts))
    article_text = clean_text(" ".join(parser.article_parts))
    full_text = clean_text(" ".join(parser.text_parts))

    if len(press_text) >= 100:
        return press_text[:MAX_BODY_CHARS]

    if len(article_text) >= 100:
        return article_text[:MAX_BODY_CHARS]

    return full_text[:MAX_BODY_CHARS]

def classify_text(title, body=""):
    """
    店舗の新規開店・閉店・移転・改装だけを抽出する。
    本文だけで候補にする場合は、店舗語と実際の動作表現を厳格に確認する。
    """

    title = clean_text(title)
    body = clean_text(body)
    combined = title + " " + body

    navigation_words = [
        "カレンダーで探す", "情報一覧", "記事一覧",
        "店舗一覧", "開店一覧", "閉店一覧",
        "検索結果", "カテゴリ一覧", "サイトマップ",
    ]
    if any(word in title for word in navigation_words):
        return [], "一覧・ナビ除外"

    # 行政発表・表敬訪問・任命などは店舗の開閉店情報ではない。
    administrative_title_words = [
        "委嘱", "表敬訪問", "キャンペーン", "アンバサダー",
        "任命", "就任", "激励会", "贈呈", "寄贈",
        "感謝状", "設立報告", "訪問されました",
    ]
    if any(word in title for word in administrative_title_words):
        return [], "行政活動・表敬訪問除外"

    non_shop_facility_words = [
        "公園", "郷土館", "資料館", "博物館", "美術館",
        "ミュージアム", "道の駅", "交流スペース",
        "子育て支援センター", "地域包括支援センター",
        "福祉センター", "ハローワーク", "公共職業安定所",
        "就労移行支援", "障害福祉サービス",
        "ホテル", "旅館", "宿泊施設", "民泊", "ゲストハウス",
    ]
    explicit_shop_words = [
        "店舗", "売店", "テナント", "カフェ", "飲食店",
        "レストラン", "ショップ", "専門店",
    ]
    if (
        any(word in title for word in non_shop_facility_words)
        and not any(word in title for word in explicit_shop_words)
    ):
        return [], "公共・文化施設除外"

    business_words = [
        "店舗", "飲食店", "商業施設", "テナント",
        "カフェ", "喫茶", "レストラン", "美容室", "理容室",
        "サロン", "ジム", "フィットネス", "スタジオ",
        "専門店", "ショップ", "スーパー", "ドラッグストア",
        "書店", "薬局", "コンビニ", "百貨店", "ショッピング",
        "モール", "売場", "小売", "物販",
    ]
    event_words = [
        "イベント", "開催", "フェア", "祭り", "マルシェ",
        "講座", "体験会", "研修会", "審議会", "会議",
        "大会", "式典", "表彰", "募集", "オープンキャンパス",
        "ワークショップ", "説明会", "講演会",
    ]
    strong_movement_words = [
        "新店", "新規開店", "新規オープン", "閉店",
        "営業終了", "営業を終了", "閉業", "廃業", "最終営業日", "店舗移転", "移転",
        "リニューアルオープン", "改装オープン",
    ]

    title_has_business = any(word in title for word in business_words)
    strong_movement = any(word in title for word in strong_movement_words)
    event_context = any(word in title for word in event_words)

    campaign_words = ["セール", "記念イベント", "キャンペーン", "フェア", "開催"]
    if any(word in title for word in campaign_words) and not any(
        phrase in title for phrase in ("閉店のお知らせ", "営業終了のお知らせ", "移転のお知らせ", "新店オープン")
    ):
        return [], "販促・イベント除外"
    if event_context and not strong_movement:
        return [], "イベント除外"

    categories = []
    if any(word in title for word in ["閉店", "営業終了", "営業を終了", "閉業", "廃業", "最終営業日"]):
        categories.append("閉店")

    title_has_store_suffix = bool(re.search(r"[一-龥ぁ-んァ-ヶA-Za-z0-9ー・〇０-９]{2,}店", title))
    if any(word in title for word in ["移転", "店舗移転"]):
        if title_has_business or title_has_store_suffix or "店舗移転" in title:
            categories.append("移転")

    if any(word in title for word in [
        "リニューアル", "改装オープン",
        "リニューアルオープン", "改装",
    ]):
        if title_has_business or "リニューアルオープン" in title:
            categories.append("リニューアル")

    explicit_new_store = bool(re.search(
        r"新店(?:オープン|開店|が|を|、|「|『|：|:)",
        title,
    ))
    english_new_open = bool(
        re.search(r"\b(?:NEW\s+)?OPEN\b", title, flags=re.IGNORECASE)
        and ("新店" in title or "NEW" in title.upper())
    )
    if explicit_new_store or english_new_open or any(word in title for word in [
        "新規開店", "新規オープン",
        "オープン", "開店", "出店", "開業",
    ]):
        explicit_opening = (
            explicit_new_store
            or english_new_open
            or any(word in title for word in ["新規開店", "新規オープン"])
        )
        if (
            (explicit_opening or title_has_business)
            and "リニューアル" not in categories
        ):
            categories.append("新店・開店")

    # 地域名と店舗の動きがタイトルに明記されている場合は、
    # 店名に業種語がなくても「要確認候補」として拾う。
    # 例:「ケーズデンキ山口店オープン」「サイゼリヤ...山陽小野田市...オープン」
    local_context = any(area in combined for area in JAPAN_AREAS) or "山口県内" in combined
    if not categories and local_context:
        title_has_shop_name = bool(re.search(
            r"(?:[一-龥ぁ-んァ-ヶA-Za-z0-9ー・]{2,}(?:店|店舗)|県内初(?:出店|進出))",
            title,
        ))
        if title_has_shop_name:
            if any(word in title for word in ["閉店", "営業終了", "営業を終了", "閉業", "廃業"]):
                categories.append("閉店")
            elif any(word in title for word in ["移転", "移転オープン"]):
                categories.append("移転")
            elif any(word in title for word in ["リニューアル", "改装オープン"]):
                categories.append("リニューアル")
            elif any(word in title for word in ["オープン", "開店", "開業", "出店", "進出"]):
                categories.append("新店・開店")
        if categories:
            return list(dict.fromkeys(categories)), "地域・店舗名・動向／要確認"

    # 本文のみで候補にする場合は、汎用語「店」「市場」では判定しない。
    # 「店舗がオープンしました」など、実際の動作が完了・予定した表現を要求する。
    if not categories and body:
        body_business_words = [
            "店舗", "飲食店", "商業施設", "テナント",
            "カフェ", "喫茶", "レストラン", "美容室", "理容室",
            "サロン", "ジム", "フィットネス", "スタジオ",
            "専門店", "ショップ", "スーパー", "ドラッグストア",
            "書店", "薬局", "コンビニ", "百貨店", "モール",
        ]
        body_patterns = [
            ("閉店", r"(?:閉店|営業終了|営業を終了|閉業|廃業)(?:しました|します|することになりました|いたします|する予定です|予定です|へ)"),
            ("移転", r"(?:移転|移転オープン)(?:しました|します|することになりました|する予定です|予定です)"),
            ("リニューアル", r"(?:リニューアルオープン|改装オープン)(?:しました|します|する予定です|予定です)"),
            ("新店・開店", r"(?:オープン|開店|開業|出店|営業開始|営業を開始|開設)(?:しました|します|いたしました|いたします|する予定です|予定です|予定|へ)"),
        ]
        body_sentences = [
            clean_text(part)
            for part in re.split(r"[。.!?！？\n]+", body)
            if clean_text(part)
        ]
        for sentence in body_sentences:
            if not any(word in sentence for word in body_business_words):
                continue
            for category, pattern in body_patterns:
                if re.search(pattern, sentence):
                    categories.append(category)
                    break
            if categories:
                break

        if categories:
            return list(dict.fromkeys(categories)), "本文・要確認"

    if categories:
        return list(dict.fromkeys(categories)), "タイトル"

    return [], "分類要確認"

def extract_store_name_from_body(text):
    """記事本文の引用符付き店舗名を抽出する。"""
    text = clean_text(text)
    quote_pairs = [("「", "」"), ("『", "』")]
    movement_words = ("オープン", "営業を開始")
    for opening_quote, closing_quote in quote_pairs:
        start = 0
        while True:
            left = text.find(opening_quote, start)
            if left < 0:
                break
            right = text.find(closing_quote, left + 1)
            if right < 0:
                break
            name = clean_text(text[left + 1:right])
            tail = text[right + 1:right + 30]
            if 2 <= len(name) <= 60 and (
                tail.lstrip().startswith(("が", "は"))
                and any(word in tail for word in movement_words)
            ):
                return name
            start = right + 1
    return ""


def build_candidate_title(title, body, source_name):
    title = clean_text(title)
    store_name = extract_store_name_from_body(body)
    if store_name and "店舗オープン情報" in title:
        return f"新店オープン：{store_name}（{source_name}）"
    if store_name and "リフレッシュオープン" in title:
        return f"リニューアルオープン：{store_name}（{source_name}）"
    return title


def extract_opening_date(text):
    """同一文内で開店表現と結びついた日付だけを抽出する。"""
    text = clean_text(text)
    sentences = re.split(r"(?<=[。！？])", text)
    date_pattern = re.compile(
        r"(?<!\d)((?:20\d{2}|\d{2})年\d{1,2}月\d{1,2}日)"
        r"(?:[（(][月火水木金土日](?:曜)?[）)])?"
    )
    movement_pattern = re.compile(
        r"(?:オープン(?!情報)|開店しました|開店します|営業開始|営業を開始|New\s+Open|新規オープン)",
        flags=re.IGNORECASE,
    )
    for sentence in sentences:
        if not movement_pattern.search(sentence):
            continue
        match = date_pattern.search(sentence)
        if not match:
            continue
        date_text = match.group(1)
        year_match = re.match(r"(20\d{2}|\d{2})年", date_text)
        year = int(year_match.group(1))
        if year < 100:
            year += 2000
            date_text = re.sub(r"^\d{2}年", f"{year}年", date_text)
        return date_text
    return ""


def extract_published_date(parser, body):
    """
    公開日として明示されたメタ情報を優先。
    本文中で最初に見つかった日付は公開日と断定しない。
    """

    for item in parser.meta_dates:
        value = clean_text(item.get("value"))

        if value:
            return value, "メタ情報"

    # 本文の日付は公開日と断定できないため空欄にする
    return "", "日付確認が必要"


def extract_area(text):
    text = clean_text(text)

    found = []

    for area in JAPAN_AREAS:
        if area in text and area not in found:
            found.append(area)

    return found


def resolve_area(text, default_area=""):
    """記事本文に地域があれば優先し、公式施設の所在地は補完情報として使う。"""
    areas = extract_area(text)
    return areas if areas else ([default_area] if default_area else [])


def is_relevant_page(title, body):
    categories, basis = classify_text(
        title,
        body,
    )

    return categories, basis


# ==================================================
# 候補ページの取得
# ==================================================

def inspect_candidate(
    target_url,
    link_title,
    source_name,
    source_page,
    default_area="",
    default_address="",
    audit_log=None,
):
    article_title = clean_text(link_title)
    body = ""
    published_date = ""
    date_basis = "日付確認が必要"
    status = "未確認・公開禁止"

    try:
        html = fetch_page(target_url)

        if not html:
            if audit_log is not None:
                audit_log.append({
                    "title": article_title,
                    "url": target_url,
                    "source_name": source_name,
                    "result": "取得不可",
                    "reason": "HTML本文を取得できませんでした",
                })
            return None

        parser = PageParser()
        parser.feed(html)
        article_title = (
            clean_text(" ".join(parser.title_parts))
            or article_title
        )

        body = extract_page_text(parser)
        # 公式商業施設の個別テナント記事に限り、施設公式アクセス情報の住所を補完する。
        # テナントが施設内にあることは当該施設の公式記事本文で確認できる場合のみ使用。
        if default_address and default_address not in body:
            body = clean_text(f"{body} 施設所在地（公式アクセス情報）: {default_address}")
        published_date, date_basis = (
            extract_published_date(parser, body)
        )
        article_title = build_candidate_title(
            article_title,
            body,
            source_name,
        )

        categories, category_basis = classify_text(
            article_title,
            body,
        )

        if not categories:
            if audit_log is not None:
                audit_log.append({
                    "title": article_title,
                    "url": target_url,
                    "source_name": source_name,
                    "result": "除外",
                    "reason": category_basis,
                })
            return None

        if audit_log is not None:
            audit_log.append({
                "title": article_title,
                "url": target_url,
                "source_name": source_name,
                "result": "候補",
                "reason": category_basis,
                "category": categories,
            })

        area = resolve_area(
            article_title + " " + body,
            default_area,
        )

        item_id = hashlib.sha256(
            target_url.encode("utf-8")
        ).hexdigest()[:16]

        return {
            "id": item_id,
            "title": article_title,
            "url": target_url,
            "source_name": source_name,
            "source_page": source_page,
            "category": categories,
            "category_basis": category_basis,
            "published_date": published_date,
            "date_basis": date_basis,
            "opening_date": extract_opening_date(article_title + " " + body),
            "opening_date_basis": "本文・見出し記載／要確認",
            "area": area,
            "body_excerpt": body[:1000],
            "checked_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "status": status,
        }

    except (
        URLError,
        HTTPError,
        TimeoutError,
        ValueError,
        OSError,
    ) as error:
        print(
            "候補取得失敗:",
            target_url,
            str(error)[:120],
        )
        if audit_log is not None:
            audit_log.append({
                "title": article_title,
                "url": target_url,
                "source_name": source_name,
                "result": "取得失敗",
                "reason": str(error)[:180],
            })

        return None


# ==================================================
# メイン処理
# ==================================================

def main():
    os.makedirs(os.path.dirname(OUTPUT_FILE) or "data", exist_ok=True)

    checked_at = datetime.now(
        timezone.utc
    ).isoformat()

    source_checks = []
    candidates = []
    scanned_pages = []
    article_audit = []
    inspected_article_urls = set()

    for source in SOURCES:
        print("調査開始:", source["name"])

        result = {
            "name": source["name"],
            "url": source["url"],
            "checked_at": checked_at,
            "status": "check_needed",
            "pages_scanned": 0,
            "fetch_errors": [],
            "note": "",
        }

        queue = [source["url"]]
        visited = set()
        queued = {source["url"]}
        successful_pages = 0
        article_checks = 0

        while queue and len(visited) < MAX_PAGES_PER_SOURCE:
            current_url = queue.pop(0)
            queued.discard(current_url)

            if current_url in visited:
                continue

            if not is_same_domain(
                current_url,
                source["domain"],
            ):
                continue

            visited.add(current_url)

            try:
                html = fetch_page(current_url)

                if not html:
                    continue

                successful_pages += 1
                parser = PageParser()
                parser.feed(html)

                page_title = clean_text(
                    " ".join(parser.title_parts)
                )

                page_text = extract_page_text(parser)
                page_published_date, page_date_basis = extract_published_date(
                    parser, page_text
                )

                scanned_pages.append({
                    "published_date": page_published_date,
                    "date_basis": page_date_basis,
                    "source_name": source["name"],
                    "title": page_title,
                    "url": current_url,
                    "checked_at": checked_at,
                })

                if source.get("kind") == "shop_listing":
                    entries = extract_shop_listing_entries(
                        parser.text_parts,
                        facility_name=source.get("facility_name", source["name"].replace("公式・新店情報", "").replace("公式・ショップ一覧", "")),
                        area=source.get("default_area", ""),
                    )
                    for entry in entries:
                        title = (
                            f"{entry['store_name']}（{entry['facility_name']}）"
                            f"{entry['opening_date']}オープン"
                        )
                        item_id = hashlib.sha256(
                            f"{current_url}|{entry['store_name']}|{entry['opening_date']}".encode("utf-8")
                        ).hexdigest()[:16]
                        body_parts = [
                            f"店名「{entry['store_name']}」は"
                            f"{entry['opening_date']}に"
                            f"{shop_listing_opening_status(entry['opening_date'])}",
                            f"施設名: {entry['facility_name']}",
                        ]
                        if entry.get("industry"):
                            body_parts.append(f"業種: {entry['industry']}")
                        if entry.get("floor"):
                            body_parts.append(f"場所: {entry['floor']}")
                        facility_address = clean_text(source.get("default_address", ""))
                        if facility_address:
                            body_parts.append(f"施設所在地（公式アクセス情報）: {facility_address}")
                        candidate = {
                            "id": item_id,
                            "title": title,
                            "url": current_url,
                            "source_name": source["name"],
                            "source_page": current_url,
                            "category": ["新店・開店"],
                            "category_basis": "商業施設公式・新店一覧／要確認",
                            "published_date": page_published_date,
                            "date_basis": (
                                f"公式施設の掲載ページの公開日メタ情報（{page_date_basis}）。"
                                "開店日とは区別"
                                if page_published_date else
                                "公式施設の現行新店一覧を確認。掲載ページの公開日メタ情報なし。開店日とは区別"
                            ),
                            "opening_date": entry["opening_date"],
                            "store_name": entry["store_name"],
                            "facility_name": entry["facility_name"],
                            "source_record_type": "official_shop_listing",
                            "source_checked_at": checked_at,
                            "area": entry["area"],
                            "industry": entry.get("industry", ""),
                            "floor": entry.get("floor", ""),
                            "facility_address": facility_address,
                            "body_excerpt": clean_text("。".join(body_parts)),
                            "checked_at": checked_at,
                            "status": "未確認・公開禁止",
                        }
                        candidates.append(candidate)
                        article_audit.append({
                            "title": title,
                            "url": current_url,
                            "source_name": source["name"],
                            "result": "候補",
                            "reason": "商業施設公式・新店一覧／要確認",
                            "category": ["新店・開店"],
                            "opening_date": entry["opening_date"],
                        })
                    if entries:
                        print("施設公式の新店掲載:", len(entries))
                    continue

                for link in parser.links:
                    title = clean_text(link["title"])

                    target_url = normalize_url(
                        current_url,
                        link["url"],
                    )

                    if not title or not target_url:
                        continue

                    if not is_same_domain(
                        target_url,
                        source["domain"],
                    ):
                        continue

                    path = urlparse(
                        target_url
                    ).path.lower()

                    should_follow = any(
                        word in path
                        for word in PRIORITY_WORDS
                    )

                    if (
                        should_follow
                        and target_url not in visited
                        and target_url not in queued
                        and len(visited) + len(queue)
                        < MAX_PAGES_PER_SOURCE
                    ):
                        queue.append(target_url)
                        queued.add(target_url)

                    categories, basis = classify_text(
                        title,
                        "",
                    )

                    # 見出しだけでは判定できない記事もあるため、
                    # 公式サイトの個別記事URLは本文を確認する。
                    # 一覧・検索ページを大量取得しないよう上限を設ける。
                    check_article_body = (
                        is_article_url(target_url)
                        and article_checks < MAX_ARTICLE_CHECKS_PER_SOURCE
                    )
                    if not categories and not check_article_body:
                        continue

                    # 同じ記事が複数の一覧ページに掲載されていても、
                    # 本文取得・監査ログはURLごとに1回だけ行う。
                    if target_url in inspected_article_urls:
                        continue
                    inspected_article_urls.add(target_url)

                    if check_article_body:
                        article_checks += 1

                    candidate = inspect_candidate(
                        target_url=target_url,
                        link_title=title,
                        source_name=source["name"],
                        source_page=current_url,
                        default_area=source.get("default_area", ""),
                        default_address=source.get("default_address", ""),
                        audit_log=article_audit,
                    )

                    if candidate:
                        candidates.append(candidate)

                    time.sleep(REQUEST_DELAY)

                time.sleep(REQUEST_DELAY)

            except (
                URLError,
                HTTPError,
                TimeoutError,
                ValueError,
                OSError,
            ) as error:
                error_record = {
                    "url": current_url,
                    "error": str(error)[:180],
                }
                result["fetch_errors"].append(error_record)
                print(
                    "取得失敗:",
                    current_url,
                    str(error)[:150],
                )

        result["pages_scanned"] = successful_pages

        if successful_pages and result["fetch_errors"]:
            result["status"] = "partial"
        elif successful_pages:
            result["status"] = "reachable"
        else:
            result["status"] = "check_needed"

        result["note"] = (
            "成功ページ数と取得失敗を分けて記録。"
            "一時的な通信・SSLエラーは1回再試行。"
            "公開日は明示的なメタ情報を優先。"
            "公開前に元記事を確認してください。"
        )

        source_checks.append(result)

    # URL単位で重複を整理
    unique = {}

    for item in candidates:
        dedup_key = item.get("id") or item["url"]

        if dedup_key not in unique:
            unique[dedup_key] = item
            continue

        existing = unique[dedup_key]

        if (
            len(item.get("body_excerpt", ""))
            > len(existing.get("body_excerpt", ""))
        ):
            unique[dedup_key] = item

    output = {
        "generated_at": checked_at,
        "area": DEFAULT_PREFECTURE["name"],
        "prefecture": DEFAULT_PREFECTURE["id"],
        "purpose": (
            "公式サイトから記事候補を抽出し、"
            "本文・公開日候補・分類・地域を記録"
        ),
        "note": (
            "公開日が明示されたメタ情報を優先します。"
            "本文内の日付を公開日と断定しません。"
            "地域を判定できない場合は空欄です。"
            "すべて未確認のため、自動公開しません。"
        ),
        "sources": source_checks,
        "scanned_pages": scanned_pages,
        "article_audit": article_audit,
        "article_audit_count": len(article_audit),
        "article_audit_unique_urls": len({
            item.get("url") for item in article_audit
            if item.get("url")
        }),
        "candidates": list(unique.values()),
    }

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            output,
            file,
            ensure_ascii=False,
            indent=2,
        )

    print("確認した情報源:", len(source_checks))
    print("調査したページ:", len(scanned_pages))
    print("記事候補:", len(unique))
    print("保存先:", OUTPUT_FILE)

    for item in unique.values():
        print(
            "-",
            item["category"],
            item["area"],
            item["title"],
            item["url"],
        )


if __name__ == "__main__":
    main()