import html
from http.client import HTTPException, IncompleteRead
from html.parser import HTMLParser
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prefecture_config import load_config, get_default_prefecture
from prefecture_runtime import get_runtime_prefecture, get_data_file

DEFAULT_PREFECTURE = get_runtime_prefecture()
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_FILE = get_data_file("rss_candidates.json", DEFAULT_PREFECTURE)
JST = timezone(timedelta(hours=9))
UTC = timezone.utc
RECENT_DAYS = 30
MAX_ITEMS_PER_SOURCE = 100
MAX_ARTICLE_PAGE_REQUESTS = 300
# Google News uses a signed internal RPC to resolve modern opaque article IDs.
# Bound the sample and reserve enough of the 300-page budget for publisher
# pages and non-Google sources. Each successful resolution may require one
# extra publisher-page fetch, so 120 attempts reserve at most 240 requests.
MAX_GOOGLE_NEWS_URL_RESOLUTIONS = 120
GOOGLE_NEWS_RESOLUTION_DELAY_SECONDS = 2.5
# National discovery can opt in to page enrichment without changing regional runs.
FETCH_ARTICLE_PAGES_ALWAYS = False
# Optional bounded retries and pacing; regional collection defaults remain unchanged.
RSS_FETCH_RETRIES = 0
RSS_SOURCE_DELAY_SECONDS = 0.0
USER_AGENT = "Mozilla/5.0 (compatible; YamaguchiLocalUpdate/1.1)"

RSS_SOURCES = [
    # Existing, vetted Yamaguchi feeds remain unchanged.
    {"name": "山口県公式・報道発表", "url": "https://www.pref.yamaguchi.lg.jp/rss/10/list10.xml", "area": ["山口県内"]},
    {"name": "山口宇部経済新聞", "url": "https://yamaguchi.keizai.biz/rss.xml", "area": ["山口市", "宇部市", "山陽小野田市", "美祢市", "防府市", "萩市", "長門市"]},
    {"name": "号外NET 山口市・防府市", "url": "https://yamaguchi-hofu.goguynet.jp/feed/", "area": ["山口市", "防府市"]},
    {"name": "号外NET 宇部市・山陽小野田市", "url": "https://ube-sanyoonoda.goguynet.jp/feed/", "area": ["宇部市", "山陽小野田市"]},
]
HTML_SOURCES = [
    {"name": "山口新聞 開店・閉店一覧", "url": "https://yama.minato-yamaguchi.co.jp/topics/shops/", "area": ["山口県内"]},
    {"name": "開店閉店.com 山口カテゴリ", "url": "https://kaiten-heiten-24.com/category/yamaguchi/", "area": ["山口県内"]},
]

if DEFAULT_PREFECTURE["id"] != load_config()["default_prefecture"]:
    # Regional official sources are discovered from configuration only.
    # No third-party or neighboring-prefecture feeds are inherited.
    RSS_SOURCES = []
    HTML_SOURCES = [
        {
            "name": source["name"],
            "url": source["url"],
            "area": [source.get("default_municipality", DEFAULT_PREFECTURE["name"])],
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

KEYWORD_GROUPS = {
    "新店・開店": ["新店", "新店舗", "新規開店", "新規出店", "オープン", "開店", "開業", "出店",
                  "グランドオープン", "プレオープン", "初出店", "開店予定", "開業予定",
                  "オープン予定", "新たにオープン", "新しくオープン"],
    "閉店": ["閉店", "営業終了", "閉業", "店じまい", "閉店のお知らせ", "閉店しました", "閉店予定", "営業を終了"],
    "移転": ["移転", "移転オープン", "移転のお知らせ", "移転しました", "移転予定", "移転先"],
    "リニューアル": ["リニューアル", "改装オープン", "リニューアルオープン", "営業再開", "リニューアル予定", "改装"],
}
EXCLUDE_TITLE_KEYWORDS = [
    "求人", "アルバイト募集", "スタッフ募集", "採用情報", "正社員募集",
    "イベント情報", "イベント開催", "マルシェ開催", "フェス開催", "祭り開催",
    "ワークショップ開催", "参加者募集", "出店者募集", "整備計画", "建設計画",
    "入札", "議会", "市長会見", "補助金", "公式ウェブサイト", "公式サイト",
    "ホームページをリニューアル", "市役所", "県庁", "図書館", "学校", "小学校",
    "中学校", "高校", "公民館", "体育館", "庁舎", "公共施設", "交流拠点施設",
    "郷土館", "体験交流公園", "子育て支援拠点",
]
STRONG_STORE_WORDS = ["新店", "新店舗", "オープン", "開店", "閉店", "移転", "リニューアル", "改装オープン"]

def now_jst():
    return datetime.now(JST)

def clean_text(value):
    if not value:
        return ""
    value = html.unescape(str(value))
    value = re.sub(r"<[^>]+>", " ", value).replace("\xa0", " ")
    return re.sub(r"\s+", " ", value).strip()

def local_name(tag):
    return tag.split("}")[-1].split(":")[-1].lower()

def get_child_text(element, names):
    names = {n.lower().split(":")[-1] for n in names}
    for child in element:
        if local_name(child.tag) in names:
            value = "".join(child.itertext()).strip()
            if value:
                return clean_text(value)
    return ""

def get_link(element):
    for child in element:
        if local_name(child.tag) != "link":
            continue
        href = child.attrib.get("href", "").strip()
        if href and child.attrib.get("rel", "alternate") == "alternate":
            return href
        value = "".join(child.itertext()).strip()
        if value:
            return value
    return ""

def normalize_url(url):
    try:
        p = urlsplit((url or "").strip())
        tracking = {"fbclid", "gclid", "yclid", "mc_cid", "mc_eid"}
        query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                 if k.lower() not in tracking and not k.lower().startswith("utm_")]
        return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/") or "/", urlencode(query), ""))
    except (ValueError, TypeError, AttributeError):
        return (url or "").strip()

def parse_date(value):
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(JST)
    except (TypeError, ValueError, OverflowError):
        pass
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(JST)
    except (TypeError, ValueError, OverflowError):
        return None

def extract_published_date(element):
    # RSS/Atomの公開日フィールドのみを採用。本文の日付は公開日と誤認しやすいため使用しない。
    for child in element.iter():
        tag_name = local_name(child.tag)
        namespace = child.tag.partition("}")[0].lower() if "}" in child.tag else ""
        # Atom <updated> is a modification timestamp, not reliable publication evidence.
        # Unqualified <date> is ambiguous; accept only explicit RSS/Atom publication
        # fields and namespaced Dublin Core dates.
        is_dublin_core_date = (
            tag_name == "date"
            and ("purl.org/dc/elements" in namespace or "purl.org/dc/terms" in namespace)
        )
        if tag_name in {"pubdate", "published"} or is_dublin_core_date:
            parsed = parse_date("".join(child.itertext()).strip())
            if parsed:
                return parsed
    return None

def classify_text(text):
    text = clean_text(text)
    return [cat for cat, words in KEYWORD_GROUPS.items() if any(w in text for w in words)]

def has_body_movement_evidence(description):
    """Require an action phrase in the RSS body; keyword mentions alone are insufficient."""
    description = clean_text(description)
    if re.search(r"(?:オープン|開店|開業)から.{0,12}\d+周年", description):
        return False
    return bool(re.search(
        r"(?:オープン|開店|開業|出店|移転|閉店|営業終了|リニューアル)"
        r"(?:し(?:た|ている|ます)|する|を開始|予定|を予定|した)",
        description,
    ))


def exclusion_reason(title, description):
    """Return a stable diagnostic reason for a rejected RSS item, or an empty string."""
    title = clean_text(title)
    description = clean_text(description)
    combined = title + " " + description

    # 「オープンラボを活用した講座」等は店舗の開店情報ではない。
    # 一方、実店舗を示す語が同時にある場合は通常の判定へ進める。
    commercial_context = re.search(
        r"店舗|飲食店|カフェ|喫茶|レストラン|美容室|理容室|サロン|"
        r"テナント|ショップ|専門店|スーパー|ドラッグストア|書店|薬局|コンビニ|"
        r"店",
        combined,
    )
    if "オープンキャンパス" in title and not commercial_context:
        return "non_store_opening_phrase:オープンキャンパス"
    if (
        "オープンラボ" in title
        and re.search(r"活用|講座|研究|技術|実習|研修", combined)
        and not commercial_context
    ):
        return "non_store_opening_phrase:オープンラボ"

    title_categories = classify_text(title)
    body_evidence = has_body_movement_evidence(description)

    if not title_categories and not body_evidence:
        if re.search(r"(?:オープン|開店|開業)から.{0,12}\d+周年", description):
            return "anniversary_existing_store"
        return "no_store_movement_keyword"
    if not any(w in title for w in STRONG_STORE_WORDS):
        blocked = next((w for w in EXCLUDE_TITLE_KEYWORDS if w in title), "")
        if blocked:
            return "excluded_title_keyword:" + blocked
    if any(w in title for w in ["ウェブサイト", "ホームページ", "公式サイト"]):
        return "website_or_homepage"
    if any(w in combined for w in ["仙台経済新聞", "横浜経済新聞"]):
        return "foreign_syndicated_content"
    return ""


def is_excluded(title, description):
    return bool(exclusion_reason(title, description))

def get_freshness(published):
    if not published:
        return "日付確認が必要", None
    age = (now_jst().date() - published.date()).days
    if age < -1:
        return "未来日付・要確認", age
    age = max(age, 0)
    if age <= RECENT_DAYS:
        return "直近30日", age
    if age <= 90:
        return "31〜90日前", age
    return "90日より前", age

def fetch_rss(source):
    diagnostics = {
        "http_status": "not_checked",
        "raw_entries": 0,
        "missing_title_or_link": 0,
        "excluded_by_filter": 0,
        "no_relevant_keyword": 0,
        "accepted": 0,
        "exclusion_reason_counts": {},
        "excluded_title_samples": [],
        "error": "",
    }
    source["_diagnostics"] = diagnostics
    raw = None
    retries = max(0, int(RSS_FETCH_RETRIES))
    for attempt in range(retries + 1):
        req = urllib.request.Request(source["url"], headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                diagnostics["http_status"] = getattr(response, "status", 200)
                raw = response.read()
            break
        except HTTPError as exc:
            diagnostics["http_status"] = exc.code
            diagnostics["error"] = str(exc)[:300]
            if exc.code in {429, 500, 502, 503, 504} and attempt < retries:
                delay = min(8, 2 ** (attempt + 1))
                print(f"[RSS再試行] {source['name']}: HTTP {exc.code}, {delay}秒後")
                time.sleep(delay)
                continue
            print(f"[取得失敗] {source['name']}: {exc}")
            return []
        except (URLError, TimeoutError, OSError) as exc:
            diagnostics["http_status"] = getattr(exc, "code", "request_failed")
            diagnostics["error"] = str(exc)[:300]
            if attempt < retries:
                delay = min(8, 2 ** (attempt + 1))
                print(f"[RSS再試行] {source['name']}: {delay}秒後")
                time.sleep(delay)
                continue
            print(f"[取得失敗] {source['name']}: {exc}")
            return []
    text = raw.decode("utf-8-sig", errors="replace")
    text = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", text)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        diagnostics["error"] = f"xml_parse_error: {exc}"
        print(f"[XML解析失敗] {source['name']}: {exc}")
        return []
    items = []
    for element in root.iter():
        if local_name(element.tag) not in {"item", "entry"}:
            continue
        diagnostics["raw_entries"] += 1
        title = get_child_text(element, ["title"])
        link = get_link(element)
        description = get_child_text(element, ["description", "summary", "content", "encoded"])
        if not title or not link:
            diagnostics["missing_title_or_link"] += 1
            continue
        reason = exclusion_reason(title, description)
        if reason:
            diagnostics["excluded_by_filter"] += 1
            counts = diagnostics["exclusion_reason_counts"]
            counts[reason] = counts.get(reason, 0) + 1
            if len(diagnostics["excluded_title_samples"]) < 10:
                diagnostics["excluded_title_samples"].append({
                    "title": title[:180],
                    "description": clean_text(description)[:500],
                    "reason": reason,
                })
            continue
        categories = classify_text(title)
        category_basis = "タイトル"
        if not categories:
            categories = classify_text(description)
            category_basis = "タイトル＋RSS本文"
        if not categories:
            diagnostics["no_relevant_keyword"] += 1
            continue
        published = extract_published_date(element)
        freshness, age = get_freshness(published)
        items.append({
            "title": title, "url": link, "normalized_url": normalize_url(link),
            "source_name": source["name"], "source_url": source["url"],
            "area": source["area"], "area_status": ("地域メディアの配信対象地域として確認済み（店舗所在地は記事本文で別途確認）" if source.get("area_scope_verified") else "配信元の対象地域・店舗所在地は未確認"),
            "categories": categories, "category_basis": category_basis,
            "priority": 1 if any(c in categories for c in ["新店・開店", "閉店"]) else 2,
            "published_date": published.isoformat() if published else "",
            "freshness": freshness, "age_days": age, "description": description[:1000],
            "relevance": "タイトルから仮分類・要確認", "status": "未確認・公開禁止",
            "checked_at": now_jst().isoformat(),
        })
        if len(items) >= MAX_ITEMS_PER_SOURCE:
            break
    diagnostics["accepted"] = len(items)
    print(f"[取得完了] {source['name']}: 採用{len(items)}件 / 生記事{diagnostics['raw_entries']}件 / 除外{diagnostics['excluded_by_filter']}件 / 除外理由{diagnostics['exclusion_reason_counts']}")
    return items


class AnchorParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.anchors = []
        self.current = None
    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            attrs = dict(attrs)
            href = attrs.get("href", "")
            if href.startswith("http"):
                self.current = {"url": href, "text": ""}
    def handle_data(self, data):
        if self.current is not None:
            self.current["text"] += data
    def handle_endtag(self, tag):
        if tag.lower() == "a" and self.current is not None:
            self.current["text"] = clean_text(self.current["text"])
            if self.current["text"]:
                self.anchors.append(self.current)
            self.current = None

def date_from_url(url):
    m = re.search(r"/(20\d{2})/(\d{1,2})/(\d{1,2})(?:/|$)", url)
    if not m:
        m = re.search(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})", url)
    if not m:
        return None
    try:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=JST)
    except ValueError:
        return None

def date_from_title(title):
    """一覧見出しの先頭に明記された公開日だけを抽出する。

    記事本文中の日付や店舗の開店日を公開日として誤認しないよう、
    見出し先頭の YYYY/MM/DD・YYYY-MM-DD・YYYY年M月D日 に限定する。
    """
    value = clean_text(title)
    match = re.match(
        r"^\s*(?:【\s*)?(?P<year>20\d{2})\s*(?:/|-|年)\s*"
        r"(?P<month>\d{1,2})\s*(?:/|-|月)\s*"
        r"(?P<day>\d{1,2})\s*日?(?:\s*[】】])?",
        value,
    )
    if not match:
        return None
    try:
        return datetime(
            int(match.group("year")),
            int(match.group("month")),
            int(match.group("day")),
            tzinfo=JST,
        )
    except ValueError:
        return None


def is_non_article_listing_path(path, source=None):
    """Return True for taxonomy, pagination, and source-specific index URLs."""
    normalized_path = "/" + (path or "").strip("/")
    if normalized_path == "/":
        return True
    segments = {segment.lower() for segment in normalized_path.split("/") if segment}
    if segments.intersection({"category", "tag", "page"}):
        return True
    for excluded in (source or {}).get("exclude_paths", []):
        excluded_path = "/" + str(excluded).strip("/")
        if normalized_path == excluded_path or normalized_path.startswith(excluded_path + "/"):
            return True
    return False


def fetch_html_source(source):
    req = urllib.request.Request(source["url"], headers={"User-Agent": USER_AGENT})
    diagnostics = {
        "http_status": "not_checked",
        "stale_filtered_count": 0,
        "undated_count": 0,
        "dated_count": 0,
        "error": "",
    }
    source["_diagnostics"] = diagnostics
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            diagnostics["http_status"] = getattr(response, "status", 200)
            raw = response.read()
    except HTTPError as exc:
        diagnostics["http_status"] = exc.code
        diagnostics["error"] = str(exc)[:240]
        print(f"[HTML取得失敗] {source['name']}: {exc}")
        return []
    except (URLError, TimeoutError, OSError) as exc:
        diagnostics["http_status"] = "request_failed"
        diagnostics["error"] = str(exc)[:240]
        print(f"[HTML取得失敗] {source['name']}: {exc}")
        return []
    text = raw.decode("utf-8", errors="replace")
    parser = AnchorParser()
    parser.feed(text)
    items, seen = [], set()
    diagnostics.update({
        "stale_filtered_samples": [],
    })

    for a in parser.anchors:
        title, url = a["text"], a["url"]
        parsed_url = urlsplit(url)
        host = parsed_url.netloc.lower()
        path = parsed_url.path.rstrip("/") or "/"

        # 対象サイト以外のリンクは除外
        allowed_domains = source.get(
            "allowed_domains",
            ["minato-yamaguchi.co.jp", "kaiten-heiten-24.com", "kaiten-heiten.com"],
        )
        if not any(
            host == domain or host.endswith("." + domain)
            for domain in allowed_domains
        ):
            continue

        # トップページ・カテゴリ一覧・サイト名だけの候補を除外
        normalized = normalize_url(url)
        source_normalized = normalize_url(source["url"])
        generic_titles = {
            "開店閉店.com",
            "開店・閉店",
            "続きを読む",
            "次へ",
            "前へ",
        }

        if normalized == source_normalized:
            continue
        # Exclude taxonomy and pagination links even when nested below an
        # article namespace (for example /articles/tag/s/...). These are not
        # individual store-change articles and must not consume article fetches.
        if is_non_article_listing_path(path, source):
            continue
        if title in generic_titles or len(title) < 8:
            continue

        if normalized in seen:
            continue
        if not classify_text(title) or is_excluded(title, ""):
            continue

        # URLの日付を優先し、URLに日付がない媒体では一覧見出し先頭の
        # 明示日付を公開日として採用する。本文中の日付は使わない。
        published = date_from_url(url) or date_from_title(title)
        freshness, age = get_freshness(published)
        if published:
            diagnostics["dated_count"] += 1
        else:
            diagnostics["undated_count"] += 1

        # 現在の店舗変更情報として有用な範囲に限定する。
        # 古い記事は捨てず、件数とサンプルを情報源診断に残す。
        if age is not None and age > 90:
            diagnostics["stale_filtered_count"] += 1
            if len(diagnostics["stale_filtered_samples"]) < 5:
                diagnostics["stale_filtered_samples"].append({
                    "title": title[:160],
                    "published_date": published.date().isoformat(),
                    "age_days": age,
                    "url": url,
                })
            seen.add(normalized)
            continue

        seen.add(normalized)
        categories = classify_text(title)
        items.append({
            "title": title, "url": url, "normalized_url": normalized,
            "source_name": source["name"], "source_url": source["url"],
            "area": source["area"],
            "area_status": ("地域メディアの配信対象地域として確認済み（店舗所在地は記事本文で別途確認）" if source.get("area_scope_verified") else "配信元の対象地域・店舗所在地は未確認"),
            "categories": categories, "category_basis": "一覧タイトル",
            "priority": 1 if any(c in categories for c in ["新店・開店", "閉店"]) else 2,
            "published_date": published.isoformat() if published else "",
            "date_basis": (
                "URL内の日付" if date_from_url(url) else
                "一覧見出し先頭の明示日付" if published else
                "日付確認が必要"
            ),
            "freshness": freshness, "age_days": age, "description": "",
            "relevance": "一覧タイトルから仮分類・要確認", "status": "未確認・公開禁止",
            "checked_at": now_jst().isoformat(),
        })
        if len(items) >= MAX_ITEMS_PER_SOURCE:
            break

    source["_diagnostics"] = diagnostics
    print(
        f"[HTML取得完了] {source['name']}: {len(items)}件 "
        f"/ 90日超過除外{diagnostics['stale_filtered_count']}件 "
        f"/ 日付未確認{diagnostics['undated_count']}件"
    )
    return items

def merge_candidates(candidates):
    """Merge only records that resolve to the same normalized article URL.

    Matching titles are not sufficient evidence that two articles describe the
    same store or event; keep them separate for human review instead.
    """
    merged = {}
    for item in candidates:
        url_key = normalize_url(item.get("url", ""))
        if not url_key:
            continue
        item_sources = item.get("source_names")
        if not isinstance(item_sources, list):
            item_sources = [item.get("source_name", "")]
        item_sources = list(dict.fromkeys(str(name).strip() for name in item_sources if str(name).strip()))
        if not item_sources:
            item_sources = ["情報源不明"]
        if url_key not in merged:
            merged[url_key] = item.copy()
            merged[url_key]["area"] = list(item.get("area", []))
            merged[url_key]["categories"] = list(item.get("categories", []))
            merged[url_key]["source_names"] = item_sources
            continue
        old = merged[url_key]
        old_sources = old.get("source_names")
        if not isinstance(old_sources, list):
            old_sources = [old.get("source_name", "")]
        old["source_names"] = list(dict.fromkeys(
            [str(name).strip() for name in old_sources if str(name).strip()] + item_sources
        ))
        old["categories"] = list(dict.fromkeys(old.get("categories", []) + item.get("categories", [])))
        old["area"] = list(dict.fromkeys(old.get("area", []) + item.get("area", [])))
        if not old.get("published_date") and item.get("published_date"):
            old["published_date"] = item["published_date"]
            old["freshness"] = item.get("freshness", "日付確認が必要")
            old["age_days"] = item.get("age_days")
        if len(item.get("description", "")) > len(old.get("description", "")):
            old["description"] = item.get("description", "")
    return list(merged.values())

def sort_key(item):
    order = {"直近30日": 0, "31〜90日前": 1, "日付確認が必要": 2, "未来日付・要確認": 3, "90日より前": 4}
    date = parse_date(item.get("published_date", ""))
    # Within each freshness group, sort by actual publication date (newest first).
    # Priority is only a tie-breaker; it must not push an older story ahead of a newer one.
    return (order.get(item.get("freshness", ""), 5),
            -(date.timestamp() if date else 0),
            item.get("priority", 5), item.get("title", ""))


class ArticleTextParser(HTMLParser):
    """Extract a conservative article summary from meta descriptions and main text."""
    def __init__(self):
        super().__init__()
        self.meta_description = ""
        self.meta_dates = []
        self.title_parts = []
        self.paragraphs = []
        self.links = []
        self._in_title = False
        self._capture = None
        self._buffer = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = dict(attrs)
        if tag in {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside"}:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "meta":
            name = (attrs.get("name") or attrs.get("property") or "").lower()
            content = clean_text(attrs.get("content", ""))
            if name in {"description", "og:description", "twitter:description"} and content:
                if len(content) > len(self.meta_description):
                    self.meta_description = content
            date_name = (attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or "").lower()
            if content and date_name in {
                "article:published_time", "datepublished",
                "publishdate", "pubdate", "dc.date", "dc.date.issued",
                "og:published_time",
            }:
                self.meta_dates.append(content)
        elif tag == "time":
            date_value = attrs.get("datetime", "").strip()
            itemprop = (attrs.get("itemprop") or "").strip().lower()
            class_tokens = set((attrs.get("class") or "").lower().replace("_", "-").split())
            id_value = (attrs.get("id") or "").strip().lower().replace("_", "-")
            publication_markers = {
                "published", "pubdate", "publication-date", "published-date",
                "date-published", "entry-date", "post-date", "article-date",
            }
            if date_value and (
                itemprop == "datepublished"
                or class_tokens.intersection(publication_markers)
                or id_value in publication_markers
            ):
                self.meta_dates.append(date_value)
        elif tag == "a":
            href = (attrs.get("href") or "").strip()
            if href.startswith("https://") and href not in self.links:
                self.links.append(href)
        elif tag == "title":
            self._in_title = True
        elif tag in {"p", "article"}:
            self._capture = tag
            self._buffer = []

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside"}:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._in_title = False
        if self._capture == tag and tag in {"p", "article"}:
            text = clean_text(" ".join(self._buffer))
            if len(text) >= 25:
                self.paragraphs.append(text)
            self._capture = None
            self._buffer = []

    def handle_data(self, data):
        if self._skip_depth:
            return
        value = clean_text(data)
        if not value:
            return
        if self._in_title:
            self.title_parts.append(value)
        if self._capture in {"p", "article"}:
            self._buffer.append(value)

def extract_jsonld_published_dates(page):
    """Return explicit datePublished values from JSON-LD article metadata."""
    dates = []
    for match in re.finditer(
        r"<script\b([^>]*)>(.*?)</script\s*>",
        page or "",
        flags=re.IGNORECASE | re.DOTALL,
    ):
        attrs, raw = match.groups()
        if not re.search(r"\btype\s*=\s*['\"]application/ld\+json['\"]", attrs, flags=re.IGNORECASE):
            continue
        raw = html.unescape(raw).strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            continue

        def visit(value):
            if isinstance(value, dict):
                published = value.get("datePublished")
                if isinstance(published, str) and published.strip():
                    dates.append(published.strip())
                for child in value.values():
                    if isinstance(child, (dict, list)):
                        visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)

        visit(payload)
    return list(dict.fromkeys(dates))


class GoogleNewsMetadataParser(HTMLParser):
    """Read canonical/OG URL metadata independent of HTML attribute order."""
    def __init__(self):
        super().__init__()
        self.candidates = []

    def handle_starttag(self, tag, attrs):
        attrs = {str(k).lower(): (v or "") for k, v in attrs}
        if tag.lower() == "link" and "canonical" in attrs.get("rel", "").lower().split():
            self.candidates.append(attrs.get("href", ""))
        elif tag.lower() == "meta":
            key = (attrs.get("property") or attrs.get("name") or "").lower()
            if key in {"og:url", "twitter:url"}:
                self.candidates.append(attrs.get("content", ""))


def extract_google_news_publisher_url(page, wrapper_url):
    """Extract only explicit external publisher identity metadata from Google News HTML."""
    wrapper_host = (urlsplit(wrapper_url).hostname or "").lower()
    if wrapper_host not in {"news.google.com", "www.news.google.com"}:
        return ""
    parser = GoogleNewsMetadataParser()
    try:
        parser.feed(page or "")
    except Exception:
        return ""
    for candidate in parser.candidates:
        candidate = html.unescape(candidate.strip())
        try:
            parsed = urlsplit(candidate)
            host = (parsed.hostname or "").lower().rstrip(".")
            if parsed.scheme not in {"http", "https"} or not host:
                continue
            if host == "news.google.com" or host.endswith(".google.com") or host == "google.com":
                continue
            if parsed.username or parsed.password:
                continue
            if not re.fullmatch(r"[a-z0-9.-]+", host):
                continue
            if host == "localhost" or host.endswith((".localhost", ".local")):
                continue
            return urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))
        except ValueError:
            continue
    return ""

def build_google_news_batchexecute_body(article_id, params):
    """Build Google's current Fbv4je request body from page-provided signature data."""
    inner = json.dumps([
        "garturlreq",
        [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1], "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
        article_id, int(params["ts"]), params["sg"],
    ], ensure_ascii=False, separators=(",", ":"))
    outer = [[["Fbv4je", inner, None, "generic"]]]
    return urlencode({"f.req": json.dumps(outer, ensure_ascii=False, separators=(",", ":"))})


def parse_google_news_batch_response(response_text):
    """Extract a validated publisher URL from Google's nested batchexecute response."""
    text = (response_text or "").lstrip()
    # Google prefixes batchexecute responses with an anti-XSSI guard.
    if text.startswith(")]}'"):
        text = text[4:].lstrip("\\r\\n")
    try:
        root = json.loads(text)
    except (TypeError, ValueError):
        return ""

    def walk(value):
        if isinstance(value, str):
            # Preserve URL strings as leaves; other batchexecute fields may
            # contain another JSON document encoded as a string.
            if value.startswith(("https://", "http://")):
                yield value
                return
            try:
                nested = json.loads(value)
            except (TypeError, ValueError):
                return
            yield from walk(nested)
        elif isinstance(value, list):
            if (
                len(value) >= 3
                and value[0] == "wrb.fr"
                and value[1] == "Fbv4je"
                and isinstance(value[2], str)
            ):
                try:
                    payload = json.loads(value[2])
                except (TypeError, ValueError):
                    payload = None
                if payload is not None:
                    yield from walk(payload)
            else:
                for child in value:
                    yield from walk(child)

    for candidate in walk(root):
        if not isinstance(candidate, str):
            continue
        try:
            parsed = urlsplit(candidate)
            host = (parsed.hostname or "").lower().rstrip(".")
            if parsed.scheme not in {"http", "https"} or not host:
                continue
            if host == "google.com" or host.endswith(".google.com") or host == "news.google.com":
                continue
            if parsed.username or parsed.password or host == "localhost" or host.endswith((".localhost", ".local")):
                continue
            if not re.fullmatch(r"[a-z0-9.-]+", host):
                continue
            return urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))
        except ValueError:
            continue
    return ""


def resolve_google_news_article_url(wrapper_url, page):
    """Resolve a modern Google News article ID through its signed Fbv4je endpoint."""
    host = (urlsplit(wrapper_url).hostname or "").lower()
    if host not in {"news.google.com", "www.news.google.com"}:
        return "", "not_google_news_wrapper"
    match = re.search(r"/(?:rss/)?articles/([A-Za-z0-9_-]+)", urlsplit(wrapper_url).path)
    signature = re.search(r"""data-n-a-sg=["']([^"']+)["']""", page or "")
    timestamp = re.search(r"""data-n-a-ts=["'](\d+)["']""", page or "")
    if not match or not signature or not timestamp:
        return "", "signature_missing"
    body = build_google_news_batchexecute_body(match.group(1), {"sg": signature.group(1), "ts": int(timestamp.group(1))})
    req = urllib.request.Request(
        "https://news.google.com/_/DotsSplashUi/data/batchexecute",
        data=body.encode("utf-8"),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        },
        method="POST",
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                response_text = response.read(1_000_000).decode("utf-8", errors="replace")
            resolved = parse_google_news_batch_response(response_text)
            return (resolved, "resolved" if resolved else "rpc_no_publisher_url")
        except HTTPError as exc:
            if exc.code == 429 and attempt < 2:
                retry_after = exc.headers.get("Retry-After", "")
                try:
                    delay = min(30, max(3, int(retry_after)))
                except (TypeError, ValueError):
                    delay = (5, 15)[attempt]
                print(f"[Google News再試行] HTTP 429: {delay}秒後")
                time.sleep(delay)
                continue
            return "", f"http_{exc.code}"
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            if attempt < 2:
                time.sleep((3, 8)[attempt])
                continue
            return "", "rpc_request_error:" + type(exc).__name__
    return "", "rpc_retries_exhausted"


def fetch_article_excerpt(url, resolve_google_news=False):
    """Fetch article excerpt/date and optionally resolve a Google News wrapper URL."""
    empty = {"excerpt": "", "published_date": "", "date_basis": "", "fetch_status": "unknown", "publisher_url": "", "publisher_resolution_status": "not_attempted"}
    if not url or urlsplit(url).scheme not in {"http", "https"}:
        return empty
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "ja,en-US;q=0.7,en;q=0.5",
    })
    raw = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=12) as response:
                content_type = response.headers.get("Content-Type", "").lower()
                final_url = response.geturl()
                final_parts = urlsplit(final_url)
                if final_parts.scheme not in {"http", "https"} or not final_parts.hostname:
                    return {**empty, "fetch_status": "unsafe_redirect"}
                if content_type and "html" not in content_type and "text/html" not in content_type:
                    return {**empty, "fetch_status": "unsupported_content_type", "final_url": final_url}
                try:
                    raw = response.read(1_500_000)
                except IncompleteRead as exc:
                    # A truncated page still carries usable evidence; one
                    # broken article must never stop the whole collection.
                    raw = exc.partial or b""
                    if not raw:
                        raise
            break
        except HTTPError as exc:
            if exc.code == 429 and attempt < 2:
                delay = 2 ** (attempt + 1)
                print(f"[記事本文再試行] HTTP 429: {delay}秒後")
                time.sleep(delay)
                continue
            print(f"[記事本文HTTPエラー] {url}: HTTP {exc.code}")
            return {**empty, "fetch_status": f"http_{exc.code}"}
        except (TimeoutError,):
            if attempt < 2:
                time.sleep(2 ** (attempt + 1))
                continue
            print(f"[記事本文タイムアウト] {url}")
            return {**empty, "fetch_status": "timeout"}
        except URLError as exc:
            reason = "connection_error"
            if isinstance(getattr(exc, "reason", None), TimeoutError):
                reason = "timeout"
            if attempt < 2:
                time.sleep(2 ** (attempt + 1))
                continue
            print(f"[記事本文接続失敗] {url}: {exc.reason}")
            return {**empty, "fetch_status": reason}
        except (OSError, ValueError, HTTPException) as exc:
            print(f"[記事本文取得失敗] {url}: {exc}")
            return {**empty, "fetch_status": "request_error"}
    charset = "utf-8"
    match = re.search(rb"charset=['\"]?([a-zA-Z0-9._-]+)", raw[:4096], re.I)
    if match:
        try:
            charset = match.group(1).decode("ascii", errors="ignore")
        except Exception:
            charset = "utf-8"
    try:
        page = raw.decode(charset, errors="replace")
    except LookupError:
        page = raw.decode("utf-8", errors="replace")
    publisher_url = extract_google_news_publisher_url(page, url)
    publisher_resolution_status = "metadata_resolved" if publisher_url else "not_attempted"
    if resolve_google_news and not publisher_url:
        publisher_url, publisher_resolution_status = resolve_google_news_article_url(url, page)
    parser = ArticleTextParser()
    try:
        parser.feed(page)
    except Exception as exc:
        print(f"[記事HTML解析失敗] {url}: {exc}")
        return {**empty, "fetch_status": "parse_error"}
    # Prefer explicit page metadata, then JSON-LD datePublished. Many local
    # news sites expose publication dates only in structured Article data.
    published = None
    date_basis = ""
    date_candidates = [(value, "記事ページの明示的メタ情報") for value in parser.meta_dates]
    date_candidates.extend(
        (value, "JSON-LD datePublished") for value in extract_jsonld_published_dates(page)
    )
    for raw_date, basis in date_candidates:
        published = parse_date(raw_date)
        if published:
            date_basis = basis
            break
    # Prefer a publisher-provided meta description; otherwise use a short article paragraph.
    excerpt = ""
    if parser.meta_description and len(parser.meta_description) >= 25:
        excerpt = parser.meta_description[:1000]
    paragraphs = []
    seen = set()
    for paragraph in parser.paragraphs:
        if paragraph not in seen and len(paragraph) >= 25:
            seen.add(paragraph)
            paragraphs.append(paragraph)
    if not excerpt and paragraphs:
        excerpt = " ".join(paragraphs[:3])[:1000]
    return {
        "excerpt": excerpt,
        "published_date": published.isoformat() if published else "",
        "date_basis": date_basis,
        "fetch_status": "excerpt_found" if excerpt else "html_loaded_no_excerpt",
        "final_url": final_url,
        "publisher_url": publisher_url,
        "publisher_resolution_status": publisher_resolution_status,
        "links": parser.links[:50],
    }

def google_news_resolution_method(status):
    """Return the method used to resolve a Google News wrapper."""
    return "google_news_batchexecute" if status == "resolved" else "google_news_canonical_or_og_url"


def article_fetch_priority(item):
    """Prioritize article pages likely to add store-location evidence.

    This score controls request order only. It never changes candidate eligibility,
    routing confidence, or publication permissions.
    """
    url = clean_text(item.get("url", "")).lower()
    description = clean_text(item.get("description", ""))
    title = clean_text(item.get("title", ""))
    combined = title + " " + description
    score = 0

    # Google News wrappers need resolution before publisher content can be read.
    if "news.google.com/rss/articles/" in url:
        score += 100

    # Short RSS snippets are more likely to gain useful evidence from the article page.
    if len(description) < 40:
        score += 35
    elif len(description) < 120:
        score += 18

    # Strong store-movement language is more valuable than generic "open" mentions.
    if re.search(r"新店|新店舗|新規開店|新規出店|初出店|グランドオープン|閉店|営業終了|移転オープン", title):
        score += 22
    if re.search(r"店舗|飲食店|カフェ|美容室|サロン|専門店|ショップ|テナント|店", combined):
        score += 10

    # Explicit location labels are high-value signals for a page fetch.
    if re.search(r"店舗所在地|店舗住所|出店場所|所在地|住所|アクセス", combined):
        score += 30
    if re.search(r"(?:北海道|東京都|大阪府|京都府|.{2,3}県).{0,16}(?:市|区|町|村)", combined):
        score += 15
    elif re.search(r".{1,8}(?:市|区|町|村)", title):
        score += 8

    # Do not waste scarce requests on corporate HQ data when store location is absent.
    has_store_location_label = re.search(r"店舗所在地|店舗住所|出店場所|新店舗所在地|新店舗住所", description)
    if re.search(r"本社|本店所在地|本社所在地|会社概要", description) and not has_store_location_label:
        score -= 35

    # Likely non-store or temporary topics remain reviewable but are lower fetch priority.
    if re.search(r"オープンキャンパス|オープンイノベーション|ゴルフ大会|大会開幕|商品発売|販売開始|ネットショップ|オンラインショップ|楽天市場|キャンペーン|ポップアップ|POP.?UP|期間限定", combined, re.I):
        score -= 25

    return (-score, sort_key(item))

def main():
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    all_items, source_results = [], []
    for source_index, source in enumerate(RSS_SOURCES):
        if source_index and RSS_SOURCE_DELAY_SECONDS > 0:
            time.sleep(RSS_SOURCE_DELAY_SECONDS)
        items = fetch_rss(source)
        source_results.append({"name": source["name"], "url": source["url"], "area": source["area"], "items_read": len(items), "diagnostics": source.get("_diagnostics", {})})
        all_items.extend(items)
    for source in HTML_SOURCES:
        items = fetch_html_source(source)
        source_results.append({"name": source["name"], "url": source["url"], "area": source["area"], "items_read": len(items), "method": "HTML一覧取得", "diagnostics": source.get("_diagnostics", {}), "date_note": "記事URLから日付が取得できない場合は日付確認が必要"})
        all_items.extend(items)
    candidates = merge_candidates(all_items)
    # Spend the limited article-page request budget on the newest candidates first.
    # Without this sort, old HTML-list entries can consume the cap before recent stories.
    candidates.sort(key=sort_key)
    # Fetch article pages when either the excerpt or an explicit publication date is missing.
    # Keep a request cap to limit load and Actions runtime.
    fetch_count = 0
    fetch_status_counts = Counter()
    google_resolution_attempts = 0
    google_resolution_status_counts = Counter()
    # Preserve final candidate ordering while prioritizing wrapper URLs and weak excerpts.
    fetch_queue = sorted(candidates, key=article_fetch_priority)
    for item in fetch_queue:
        description = clean_text(item.get("description", ""))
        if description and len(description) >= 40:
            item["body_excerpt"] = description[:1000]
            item["body_excerpt_method"] = "RSS description"
        else:
            item["body_excerpt"] = ""
            item["body_excerpt_method"] = "unavailable"
        if fetch_count >= MAX_ARTICLE_PAGE_REQUESTS:
            if not item.get("body_excerpt"):
                item["body_excerpt_method"] = "not_fetched_limit"
            continue
        is_google_news_wrapper = (
            (urlsplit(item.get("url", "")).hostname or "").lower()
            in {"news.google.com", "www.news.google.com"}
        )
        # Always inspect Google News wrappers: RSS title/date/description do not
        # identify the original publisher URL and cannot replace that evidence.
        if (
            not is_google_news_wrapper
            and not FETCH_ARTICLE_PAGES_ALWAYS
            and item.get("published_date")
            and item.get("body_excerpt")
        ):
            continue
        should_resolve_google_news = is_google_news_wrapper and google_resolution_attempts < MAX_GOOGLE_NEWS_URL_RESOLUTIONS
        if should_resolve_google_news and google_resolution_attempts:
            time.sleep(GOOGLE_NEWS_RESOLUTION_DELAY_SECONDS)
        page_data = fetch_article_excerpt(item.get("url", ""), resolve_google_news=should_resolve_google_news)
        fetch_count += 1
        if page_data.get("publisher_resolution_status") != "not_attempted":
            google_resolution_attempts += 1
            google_resolution_status_counts[page_data.get("publisher_resolution_status", "unknown")] += 1
        publisher_url = page_data.get("publisher_url", "")
        # Preserve the wrapper's resolution method before publisher-page data
        # is merged below; otherwise the publisher response (which has no
        # resolution status) can mislabel an RPC resolution as canonical/OG.
        publisher_resolution_status = page_data.get("publisher_resolution_status", "not_attempted")
        # A Google News wrapper is only an intermediate page. When explicit
        # publisher metadata is present, fetch the publisher article too so
        # location/title evidence comes from the original source.
        publisher_page_data = {}
        if publisher_url and fetch_count < MAX_ARTICLE_PAGE_REQUESTS:
            publisher_page_data = fetch_article_excerpt(publisher_url)
            fetch_count += 1
            item["publisher_article_fetch_status"] = publisher_page_data.get("fetch_status", "unknown")
            if publisher_page_data.get("excerpt"):
                page_data = {
                    **page_data,
                    **publisher_page_data,
                    "publisher_url": publisher_url,
                }
        item["article_fetch_status"] = page_data.get("fetch_status", "unknown")
        if page_data.get("links"):
            item["links"] = page_data["links"]
        final_url = page_data.get("final_url", "")
        original_host = (urlsplit(item.get("url", "")).hostname or "").lower()
        final_host = (urlsplit(final_url).hostname or "").lower() if final_url else ""
        # Prefer explicit publisher identity metadata from a Google News wrapper.
        # A Google-host redirect or locale query change is never counted as resolved.
        if publisher_url:
            item["article_url"] = publisher_url
            item["article_url_resolved"] = True
            item["article_url_resolution_method"] = google_news_resolution_method(
                publisher_resolution_status
            )
        elif final_url and final_host and final_host != original_host and final_host != "news.google.com":
            item["article_url"] = final_url
            item["article_url_resolved"] = True
            item["article_url_resolution_method"] = "http_redirect"
        else:
            item["article_url_resolved"] = False
            item["article_url_resolution_method"] = page_data.get("resolution_status", "not_resolved")
        fetch_status_counts[item["article_fetch_status"]] += 1
        # Keep the page-derived excerpt even when an RSS description exists.
        # Routing and location enrichment can then inspect both evidence sources.
        if page_data.get("excerpt"):
            item["article_body_excerpt"] = page_data["excerpt"]
            if not item.get("body_excerpt"):
                item["body_excerpt"] = page_data["excerpt"]
                item["body_excerpt_method"] = "article_meta_or_paragraph"
        if not item.get("published_date") and page_data.get("published_date"):
            item["published_date"] = page_data["published_date"]
            item["date_basis"] = page_data["date_basis"]
            published = parse_date(item["published_date"])
            item["freshness"], item["age_days"] = get_freshness(published)
        elif not item.get("published_date"):
            item["date_basis"] = "日付確認が必要"
        if not item.get("body_excerpt") and page_data.get("fetch_status") == "html_loaded_no_excerpt":
            item["body_excerpt_method"] = "html_loaded_no_excerpt"
        elif not item.get("body_excerpt") and page_data.get("fetch_status") not in {"excerpt_found", "html_loaded_no_excerpt"}:
            item["body_excerpt_method"] = "fetch_failed"

    for item in candidates:
        item.setdefault("article_fetch_status", "not_requested")
        item.setdefault("body_excerpt_method", "RSS description" if item.get("body_excerpt") else "not_fetched_limit")

    candidates.sort(key=sort_key)
    cats, freshness = Counter(), Counter()
    for item in candidates:
        cats.update(item["categories"])
        freshness[item["freshness"]] += 1
    result = {
        "generated_at": now_jst().isoformat(),
        "purpose": f"{DEFAULT_PREFECTURE['name']}内の新店舗・閉店・移転・リニューアル情報の候補収集",
        "prefecture": DEFAULT_PREFECTURE["id"],
        "total_candidates": len(candidates),
        "recent_candidate_count": sum(1 for x in candidates if x["freshness"] == "直近30日"),
        "category_counts": dict(cats), "freshness_counts": dict(freshness),
        "article_fetch_status_counts": dict(fetch_status_counts),
        "article_pages_requested": fetch_count,
        "article_url_resolved_count": sum(1 for x in candidates if x.get("article_url_resolved")),
        "google_news_resolution_attempts": google_resolution_attempts,
        "google_news_resolution_status_counts": dict(google_resolution_status_counts),
        "body_excerpt_method_counts": dict(Counter(x.get("body_excerpt_method", "unknown") for x in candidates)),
        "sources": source_results, "candidates": candidates,
        "notice": "すべて未確認です。自動公開は禁止。配信元の対象地域は店舗所在地を保証しません。掲載前に店舗名・所在地・日付・営業状況・情報源を確認してください。",
    }
    with OUTPUT_FILE.open("w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("RSS候補:", len(candidates), "直近30日:", result["recent_candidate_count"])
    print("カテゴリー:", dict(cats), "鮮度:", dict(freshness))
    print("記事ページ取得状況:", dict(fetch_status_counts), "確認件数:", fetch_count)
    print("本文取得方法:", dict(Counter(x.get("body_excerpt_method", "unknown") for x in candidates)))
    print("保存先:", OUTPUT_FILE)

if __name__ == "__main__":
    main()
