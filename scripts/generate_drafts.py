import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prefecture_config import get_default_prefecture
from prefecture_runtime import get_runtime_prefecture, get_data_file
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

BASE_DIR = Path(__file__).resolve().parent.parent
RUNTIME_PREFECTURE = get_runtime_prefecture()
OFFICIAL_FILE = get_data_file("source_checks.json", RUNTIME_PREFECTURE)
RSS_FILE = get_data_file("rss_candidates.json", RUNTIME_PREFECTURE)
OUTPUT_FILE = get_data_file("drafts.json", RUNTIME_PREFECTURE)
EXCLUDED_FILE = get_data_file("excluded_candidates.json", RUNTIME_PREFECTURE)
MANUAL_FILE = get_data_file("manual_candidates.json", RUNTIME_PREFECTURE)
PUBLISHED_FILE = get_data_file("published.json", RUNTIME_PREFECTURE)
JST = timezone(timedelta(hours=9))
UTC = timezone.utc
RECENT_DAYS = 30
MAX_DRAFT_AGE_DAYS = 90
ALLOWED_CATEGORIES = {"新店・開店", "閉店", "移転", "リニューアル"}

STORE_KEYWORDS = [
    "新店", "新店舗", "新規開店", "新規出店", "オープン", "開店", "開業", "出店",
    "グランドオープン", "プレオープン", "閉店", "閉館", "営業終了", "閉業", "廃業", "店じまい",
    "移転", "移転オープン", "移転先", "リニューアル", "改装オープン", "リニューアルオープン",
    "営業再開", "改装",
]
EXCLUDE_KEYWORDS = [
    "求人", "アルバイト募集", "スタッフ募集", "採用情報", "正社員募集", "イベント開催",
    "イベント情報", "マルシェ開催", "フェス開催", "祭り開催", "ワークショップ開催",
    "参加者募集", "出店者募集", "整備計画", "建設計画", "入札", "議会", "市長会見",
    "補助金", "公式ウェブサイト", "公式サイト", "ホームページをリニューアル",
]
PUBLIC_KEYWORDS = [
    "市役所", "県庁", "図書館", "小学校", "中学校", "高校", "公民館", "体育館",
    "庁舎", "公共施設", "交流拠点施設", "郷土館", "体験交流公園", "子育て支援拠点",
]


YAMAGUCHI_MUNICIPALITIES = [
    "山陽小野田市", "周防大島町", "田布施町", "上関町", "平生町", "和木町", "阿武町",
    "下関市", "宇部市", "山口市", "萩市", "防府市", "下松市", "岩国市", "光市",
    "長門市", "柳井市", "美祢市", "周南市",
]

def extract_municipality_candidates(title, body_excerpt, prefecture=None):
    """タイトル・本文抜粋から市町名候補を抽出。所在地の確定や推測は行わない。"""
    prefecture = prefecture or get_default_prefecture()
    prefecture_name = clean_text(prefecture.get("name") or "山口県")
    municipalities = list(prefecture.get("municipalities") or YAMAGUCHI_MUNICIPALITIES)
    title_text = clean_text(title or "")
    text = clean_text(f"{title_text} {body_excerpt or ''}")
    # 記事見出しの地域表示は通常、紹介対象の店舗所在地を示す。
    # 本文に運営会社の本社所在地が先に出る記事では、本文先頭の住所だけを
    # 優先すると店舗所在地を誤るため、見出しに市町が明示されていれば先に採用する。
    title_municipalities = [
        name for name in municipalities if name in title_text
    ]
    if title_municipalities:
        return sorted(
            set(title_municipalities),
            key=lambda x: municipalities.index(x)
        )

    # 県名＋市町名の明示住所を優先し、他県の同名地名を混入させない。
    # 本文中の他市の比較情報・県内店舗数などを所在地候補に混ぜない。
    municipality_pattern = "|".join(
        re.escape(name) for name in sorted(municipalities, key=len, reverse=True)
    )
    explicit_addresses = re.findall(
        re.escape(prefecture_name) + r"\s*(" + municipality_pattern + r")", text
    )
    if explicit_addresses:
        return sorted(
            set(explicit_addresses),
            key=lambda x: municipalities.index(x)
        )

    found = []
    for name in municipalities:
        if name in text:
            found.append(name)

    aliases = {
        "山陽小野田": "山陽小野田市", "周防大島": "周防大島町",
        "田布施": "田布施町", "上関": "上関町", "平生": "平生町",
        "和木": "和木町", "阿武": "阿武町", "下関": "下関市",
        "宇部": "宇部市", "山口": "山口市", "萩": "萩市",
        "防府": "防府市", "下松": "下松市", "岩国": "岩国市",
        "長門": "長門市", "柳井": "柳井市", "美祢": "美祢市",
        "周南": "周南市", "光": "光市",
    } if prefecture_name == "山口県" else {}
    suffix_pattern = (
        r"(?:店|店舗|支店|営業所|施設|ホテル|駅(?:前|周辺|近く)?|"
        r"市内|町内|市|町|周辺|市街地|商店街|中央町|新川|"
        r"で開店|に開店|でオープン|にオープン|で閉店|に閉店|"
        r"の店舗|の店|にある|に誕生|で営業)"
    )
    for alias, official in aliases.items():
        if official in found:
            continue
        if alias == "山口":
            pattern = r"山口(?!県|新聞|放送|銀行|合同庁舎)(?:" + suffix_pattern + r")"
        else:
            pattern = re.escape(alias) + r"(?:" + suffix_pattern + r")"
        if re.search(pattern, text):
            found.append(official)

    station_aliases = {
        "宇部新川駅": "宇部市", "山口駅": "山口市", "下関駅": "下関市",
        "徳山駅": "周南市", "新山口駅": "山口市", "防府駅": "防府市",
        "岩国駅": "岩国市", "下松駅": "下松市", "柳井駅": "柳井市",
        "長門市駅": "長門市", "美祢駅": "美祢市", "厚狭駅": "山陽小野田市",
        "小野田駅": "山陽小野田市", "光駅": "光市", "萩駅": "萩市",
    } if prefecture_name == "山口県" else {}
    for station, municipality in station_aliases.items():
        if station in text and municipality not in found:
            found.append(municipality)

    return sorted(set(found), key=lambda x: municipalities.index(x))

def now_jst():
    return datetime.now(JST)

def clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()

def normalize_url(url):
    url = clean_text(url)
    if not url:
        return ""
    try:
        p = urlsplit(url)
        tracking = {"fbclid", "gclid", "yclid", "mc_cid", "mc_eid"}
        query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                 if k.lower() not in tracking and not k.lower().startswith("utm_")]
        return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/") or "/", urlencode(query), ""))
    except ValueError:
        return url

def parse_date(value):
    value = clean_text(value)
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(JST)
    except (TypeError, ValueError, OverflowError):
        pass
    match = re.search(r"(20\d{2})[年./-](\d{1,2})[月./-](\d{1,2})日?", value)
    if match:
        try:
            return datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)), tzinfo=JST)
        except ValueError:
            return None
    return None

def date_from_title(title):
    """タイトルに含まれる YYYY/MM/DD・YYYY年M月D日 を日付候補として抽出する。"""
    title = clean_text(title)
    match = re.search(r"(20\d{2})[年./-](\d{1,2})[月./-](\d{1,2})日?", title)
    if not match:
        return None
    try:
        return datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)), tzinfo=JST)
    except ValueError:
        return None

def load_json(path):
    if not path.exists():
        print("ファイルなし:", path)
        return {}
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError) as error:
        print("読み込み失敗:", path, str(error))
        return {}

def normalize_categories(item):
    categories = item.get("categories", item.get("category", []))
    if not isinstance(categories, list):
        categories = [categories] if categories else []
    return list(dict.fromkeys(clean_text(x) for x in categories if clean_text(x) in ALLOWED_CATEGORIES))

def detect_categories(title):
    mapping = {
        "新店・開店": ["新店", "新店舗", "新規開店", "新規出店", "オープン", "開店", "開業", "出店", "グランドオープン", "プレオープン"],
        "閉店": ["閉店", "閉館", "営業終了", "閉業", "廃業", "店じまい"],
        "移転": ["移転"],
        "リニューアル": ["リニューアル", "改装オープン", "営業再開", "改装"],
    }
    return [cat for cat, words in mapping.items() if any(w in title for w in words)]

def has_body_movement_evidence(body_excerpt):
    """本文に店舗の開閉店・移転等を示す具体的な表現があるか確認する。"""
    body_excerpt = clean_text(body_excerpt)
    # 既存店の周年紹介は新規開店の根拠にしない。
    if re.search(r"(?:オープン|開店|開業)から.{0,12}\\d+周年", body_excerpt):
        return False
    action = r"(?:オープン|開店|開業|出店|移転|閉店|閉業|営業終了|営業を終了|リニューアル|改装オープン|営業再開)"
    endings = r"(?:しました|していました|しています|した|している|します|する|することが決ま(?:りました|った)|することを発表|する予定|予定|へ|を発表|を決定|を計画|を開始|を終了|となります|となる)"
    return bool(re.search(action + endings, body_excerpt))

def is_event_only_content(title, body_excerpt=""):
    """店舗の開業・閉店ではなく、単発イベント告知と判断できる候補を除外する。"""
    title_text = clean_text(title)
    body_text = clean_text(body_excerpt)
    # Temporary pop-up/limited-time shops are not permanent store openings.
    # Keep them reviewable only when the text explicitly says the shop becomes permanent.
    permanent_after_popup = re.search(
        r"(?:常設|恒常|常時).{0,20}(?:店舗|店|営業)|(?:常設店舗|常設店).{0,20}(?:継続|営業)",
        body_text,
    )
    temporary_popup = re.search(
        r"(?:期間限定|期間を限定|短期間|一定期間|期間中のみ|イベント期間中).{0,45}(?:ポップアップ|POP\\s*UP|ショップ|ストア|出店|営業)"
        r"|(?:ポップアップ|POP\\s*UP).{0,45}(?:期間限定|短期間|期間中のみ|一時的|限定出店)",
        title_text + " " + body_text,
        flags=re.IGNORECASE,
    )
    if temporary_popup and not permanent_after_popup:
        return True
    event_markers = (
        "オープンキャンパス", "一日限定イベント", "1日限定イベント",
        "一日イベント", "イベント", "フェア", "マルシェ", "フェス",
        "祭り", "ワークショップ", "参加者募集", "出店者募集",
        "説明会", "体験会", "講座", "展示会", "催事", "キャンペーン",
    )
    # 学校の授業・実習として一日だけ営業するレストランは新規店舗ではない。
    if re.search(r"(?:専門学校|高校|大学).{0,40}(?:在校生|学生).{0,30}(?:調理|接客).{0,30}(?:レストラン|飲食)", body_text):
        return True
    if re.search(r"(?:一日限り|1日限り|一日だけ|1日だけ|一日限定|1日限定).{0,30}(?:営業|開店|レストラン|飲食店)", body_text):
        return True
    # マルシェ等への一時的な出店・出展は、常設店舗の開店と区別する。
    if re.search(r"(?:マルシェ|イベント|フェス|祭り|催事|フェア).{0,25}(?:出店|出展)|(?:出店|出展).{0,25}(?:マルシェ|イベント|フェス|祭り|催事)", body_text):
        return True
    if not any(marker in title_text for marker in event_markers):
        return False
    # 見出しがイベント告知でも、本文に実店舗の開店・閉店等があれば候補を残す。
    commercial_context = r"(?:店舗|店|カフェ|飲食店|レストラン|美容室|サロン|専門店|ショップ|ストア|スタジオ|ジム|スクール|教室|ベーカリー|スーパー|コンビニ)"
    permanent_store_action = re.search(
        r"(?:新規出店|新規開店|オープン|開店|開業|閉店|閉業|営業終了|移転|リニューアル|改装オープン|営業再開)",
        body_text,
    )
    if permanent_store_action and re.search(commercial_context, body_text):
        return False
    store_movement = re.search(
        r"(?:新店|新店舗|新規開店|新規出店|オープン|開店|開業|閉店|営業終了|閉業|移転|リニューアル|改装オープン)",
        title_text,
    )
    return not bool(store_movement)


def is_store_news(title, body_excerpt=""):
    # 単発イベント・学校行事は店舗の開閉店情報ではないため除外。
    title_text = clean_text(title)
    if is_event_only_content(title_text, body_excerpt):
        return False
    # 学校行事・イベント告知の「オープン」は施設や店舗の開業を意味しない。
    if "オープンキャンパス" in title_text:
        return False
    if any(word in title_text for word in ["イベント", "フェア", "説明会", "体験会"]):
        actual_opening = re.search(
            r"(?:オープン|開店|開業|開館|開園)(?:し(?:た|ます|ました)|する|しました|しました)",
            title_text + " " + clean_text(body_excerpt),
        )
        if not actual_opening:
            return False
    # タイトルに動きがなくても、本文に明確な実施表現があれば候補化する。
    if not title or (not detect_categories(title) and not has_body_movement_evidence(body_excerpt)):
        return False
    # 店舗の動きが明確なタイトルだけを対象にし、公共施設等は原則除外。
    if any(w in title for w in EXCLUDE_KEYWORDS):
        if not any(w in title for w in ["新店", "新店舗", "オープン", "開店", "閉店", "移転", "リニューアル"]):
            return False
    if any(w in title for w in PUBLIC_KEYWORDS):
        if not any(w in title for w in ["店舗", "店", "カフェ", "飲食店", "美容室", "サロン", "商業施設"]):
            return False
    if any(w in title for w in ["ウェブサイト", "ホームページ", "公式サイト"]):
        return False
    return True

# Explicit non-Yamaguchi locations are excluded only when the title clearly ties
# the place name to a store/location. Missing Yamaguchi evidence alone is not enough.
FOREIGN_CITY_STORE_PATTERNS = [
    r"伊勢崎(?:市)?(?:南店|店|市内)",
    r"船橋市?(?:新船橋|船橋)(?:店|駅前|市内)",
    r"中目黒(?:店|駅周辺|エリア)",
    r"名古屋市?(?:ささしま|名駅|栄)(?:店|エリア)",
]

LISTING_URL_PARTS = ("/category/", "/tag/", "/page/", "/archive/", "/archives/")
LISTING_TITLE_PATTERNS = (
    "開店・閉店情報一覧", "開店閉店情報一覧", "新店・閉店一覧",
    "オープン情報一覧", "閉店情報まとめ", "開店情報まとめ",
    "閉店情報-業種別", "開店情報-業種別", "閉店情報 業種別", "開店情報 業種別",
)

def is_listing_candidate(title, url, source_url=""):
    """明らかな一覧・カテゴリーページだけを除外する。"""
    for candidate_url in (url, source_url):
        path = urlsplit(clean_text(candidate_url)).path.lower()
        if any(part in path for part in LISTING_URL_PARTS):
            return True
        # 開店閉店.com の業種別カテゴリーページなど、category パスを使わない一覧URL
        if re.search(r"/(?:kaiten|heiten)-gyousyubetsu/?$", path):
            return True
    normalized_title = clean_text(title)
    return any(pattern in normalized_title for pattern in LISTING_TITLE_PATTERNS)

NON_YAMAGUCHI_PREFECTURES = [
    "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県",
    "茨城県", "栃木県", "群馬県", "埼玉県", "千葉県", "東京都", "神奈川県",
    "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
    "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県",
    "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県", "広島県",
    "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県",
    "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県",
]

def is_clearly_outside_yamaguchi(title, body_excerpt="", prefecture=None):
    """Keep the legacy function name while evaluating against the selected prefecture."""
    prefecture = prefecture or get_default_prefecture()
    target_name = clean_text(prefecture.get("name") or "山口県")
    municipalities = list(prefecture.get("municipalities") or YAMAGUCHI_MUNICIPALITIES)
    title_text = clean_text(title)
    body_text = clean_text(body_excerpt)

    location_prefix = body_text[:120]
    all_prefectures = list(NON_YAMAGUCHI_PREFECTURES) + ["山口県"]
    other_prefectures = [name for name in all_prefectures if name != target_name]
    if any(name in title_text or name in location_prefix for name in other_prefectures):
        return True

    if any(name in title_text for name in municipalities) or target_name in title_text:
        return False

    aliases = prefecture.get("outside_location_aliases", {})
    for alias, outside_prefecture in aliases.items():
        if outside_prefecture != target_name and alias in title_text:
            return True

    if target_name == "山口県":
        combined = f"{title_text} {location_prefix}"
        return any(re.search(pattern, combined) for pattern in FOREIGN_CITY_STORE_PATTERNS)
    return False

def extract_approximate_event_date_text(title, body_excerpt):
    """店舗名に結び付く「11月中旬」等の曖昧な予定日を記録。日付には変換しない。"""
    title_text = unicodedata.normalize("NFKC", clean_text(title))
    body_text = unicodedata.normalize("NFKC", clean_text(body_excerpt))
    targets = re.findall(r"[「『]([^」』]{2,24})[」』]", title_text)
    relevant_sentences = [
        sentence for sentence in re.split(r"(?<=[。！？!?])", body_text)
        if any(target in sentence for target in targets)
    ] if targets else []
    search_text = " ".join(relevant_sentences) if relevant_sentences else body_text
    pattern = re.compile(
        r"(?P<date>(?:\d{1,2}月(?:初旬|上旬|中旬|下旬|末|末頃)|"
        r"近日|まもなく|今春|今夏|今秋|今冬|来春|来夏|来秋|来冬))"
    )
    action = re.compile(r"オープン|開店|開業|出店|閉店|営業終了|移転|リニューアル|営業再開")
    for sentence in re.split(r"(?<=[。！？!?])", search_text):
        if not action.search(sentence):
            continue
        match = pattern.search(sentence)
        if match:
            return match.group("date")
    return ""


def extract_event_date(title, body_excerpt, published_date=""):
    """店舗の動作語に近接する日付だけを抽出。記事公開日や無関係な日付は転用しない。"""
    body = unicodedata.normalize("NFKC", clean_text(body_excerpt))
    title_text = unicodedata.normalize("NFKC", clean_text(title))
    base = parse_date(published_date)
    action_words = (
        "オープン", "開店", "開業", "出店", "閉店", "閉業",
        "営業終了", "営業を終了", "移転", "リニューアル", "営業再開",
    )
    action_re = re.compile(
        r"オープン(?!セール|場所|情報|記念|キャンペーン)|"
        r"開店|開業|出店|閉店|閉業|営業終了|営業を終了|移転|リニューアル|営業再開"
    )
    # タイトルで特定できる店舗名が本文にある場合、その店舗に関係する文を優先する。
    # 商業施設自体のリニューアル日を、入居テナントの開店日として誤採用しない。
    title_targets = re.findall(r"[「『]([^」』]{2,24})[」』]", title_text)
    if title_targets:
        target_sentences = [
            sentence for sentence in re.split(r"(?<=[。！？!?])", body)
            if any(target in sentence for target in title_targets)
        ]
        if target_sentences:
            body = " ".join(target_sentences)
    # URL内やリンク先の年月日は、本文の店舗動作日と誤認しない。
    body = re.sub(r"https?://\S+", " ", body)

    def find_action_date(text):
        patterns = [
            re.compile(r"(?P<year>20\d{2})年(?P<month>\d{1,2})月(?:(?P<day>\d{1,2})日|(?P<end>末))"),
            re.compile(r"(?P<month>\d{1,2})月(?P<day>\d{1,2})日"),
            re.compile(r"(?<!\d)(?P<day>\d{1,2})日"),
        ]
        matches = []
        for pattern_index, pattern in enumerate(patterns):
            for match in pattern.finditer(text):
                # 日付と店舗動作語は同じ文の中にある場合だけ関連付ける。
                separators = "。！？!?\\n"
                sentence_left = max(
                    [text.rfind(mark, 0, match.start()) for mark in separators] + [-1]
                ) + 1
                following = [
                    pos for mark in separators
                    if (pos := text.find(mark, match.end())) >= 0
                ]
                sentence_right = min(following) if following else len(text)
                sentence = text[sentence_left:sentence_right]
                actions = list(action_re.finditer(sentence))
                if not actions:
                    continue
                local_start = match.start() - sentence_left
                local_end = match.end() - sentence_left
                # 「閉店した翌日」の日付は閉店日ではないため採用しない。
                valid_actions = []
                for action in actions:
                    action_start = sentence_left + action.start()
                    action_end = sentence_left + action.end()
                    date_start = match.start()
                    gap = text[min(action_end, date_start):max(action_start, date_start)]
                    if re.search(r"翌日|翌週|翌月|翌年", gap):
                        continue
                    valid_actions.append(action)
                if not valid_actions:
                    continue
                distance = min(
                    0 if a.start() <= local_start <= a.end() else
                    min(abs(a.start() - local_start), abs(a.end() - local_end))
                    for a in valid_actions
                )
                year_text = match.groupdict().get("year")
                month_text = match.groupdict().get("month")
                day_text = match.groupdict().get("day")
                is_month_end = bool(match.groupdict().get("end"))
                try:
                    if year_text:
                        year = int(year_text)
                        month = int(month_text)
                        if is_month_end:
                            next_month = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=JST)
                            value = (next_month.date() - timedelta(days=1)).isoformat()
                        else:
                            value = datetime(year, month, int(day_text), tzinfo=JST).date().isoformat()
                    elif month_text and day_text:
                        if not base:
                            continue
                        year = base.year
                        candidate = datetime(year, int(month_text), int(day_text), tzinfo=JST)
                        if abs((candidate.date() - base.date()).days) > 120:
                            continue
                        value = candidate.date().isoformat()
                    else:
                        if not base:
                            continue
                        candidate = datetime(base.year, base.month, int(match.group("day")), tzinfo=JST)
                        if abs((candidate.date() - base.date()).days) > 31:
                            continue
                        value = candidate.date().isoformat()
                    matches.append((pattern_index, distance, match.start(), value))
                except (ValueError, OverflowError):
                    continue
        if not matches:
            return ""
        matches.sort(key=lambda x: (x[0], x[1], x[2]))
        return matches[0][3]

    # 店舗名に結び付く曖昧な日付がある場合、別施設の正確な日付を流用しない。
    if extract_approximate_event_date_text(title_text, body):
        return ""
    # 本文の店舗動作日を最優先。タイトルは本文にない場合だけ調べる。
    return find_action_date(body) or find_action_date(title_text)




def ambiguous_event_date_flags(title, body_excerpt):
    """同じ文に複数の日付と店舗動作がある場合、対象日を断定せず確認へ送る。"""
    text = unicodedata.normalize(
        "NFKC", clean_text(f"{title or ''} {body_excerpt or ''}")
    )
    date_pattern = re.compile(
        r"20\d{2}年\s*\d{1,2}月\s*(?:\d{1,2}日|末)|"
        r"\d{1,2}月\s*\d{1,2}日|(?<!\d)\d{1,2}日"
    )
    action_pattern = re.compile(
        r"オープン(?!セール|場所|情報|記念|キャンペーン)|"
        r"開店|開業|出店|閉店|閉業|営業終了|営業を終了|移転|"
        r"リニューアル|営業再開"
    )
    sentences = re.split(r"(?<=[。！？!?])|\n", text)
    for sentence in sentences:
        if not action_pattern.search(sentence):
            continue
        dates = date_pattern.findall(sentence)
        if len(set(dates)) > 1:
            return ["複数日付・対象日確認"]
    return []


def municipality_conflict_flags(title, body_excerpt):
    """見出しと本文がそれぞれ異なる市町を店舗所在地として示す場合は確認へ送る。"""
    title_towns = extract_municipality_candidates(title or "", "")
    body_towns = extract_municipality_candidates("", body_excerpt or "")
    if len(title_towns) == 1 and len(body_towns) == 1 and title_towns[0] != body_towns[0]:
        return ["見出しと本文の市町が不一致"]
    return []

def event_date_review_flags(title, body_excerpt, event_date, published_date="", reference_date=None):
    """予定・実施表現と日付の矛盾を検知し、人手確認へ送る。"""
    parsed_event = parse_date(event_date)
    if not parsed_event:
        return []
    event_day = parsed_event.date()
    published = parse_date(published_date)
    today = reference_date or now_jst().date()

    text = unicodedata.normalize(
        "NFKC", clean_text(f"{title or ''} {body_excerpt or ''}")
    )
    action = re.compile(
        r"オープン|開店|開業|出店|閉店|閉業|営業終了|営業を終了|移転|"
        r"リニューアル|営業再開|改装"
    )
    plan = re.compile(
        r"予定|計画|見込み|目指し|目指す|することが決ま|する方針|"
        r"オープンする|開店する|閉店する|移転する"
    )
    completed = re.compile(
        r"しました|していました|している|した|営業を開始|営業を終了|"
        r"オープンし|開店し|閉店し|移転し|リニューアルし|終了し"
    )
    date_token = re.compile(
        rf"(?:{event_day.year}年\s*)?{event_day.month}月\s*{event_day.day}日"
    )
    relevant = [
        sentence for sentence in re.split(r"(?<=[。！？!?])", text)
        if action.search(sentence) and date_token.search(sentence)
    ]
    if not relevant:
        return []

    flags = []
    for sentence in relevant:
        is_planned = bool(plan.search(sentence))
        is_completed = bool(completed.search(sentence))
        if is_planned and event_day < today:
            flags.append("予定日経過・実施確認")
        if is_completed and published and event_day > published.date():
            flags.append("実施表現と公開日が不一致")
        if is_completed and event_day > today:
            flags.append("実施表現と未来日付が不一致")
    return list(dict.fromkeys(flags))

def parse_official_opening_date(value):
    """Parse only an exact date explicitly supplied by an official tenant listing."""
    text = unicodedata.normalize("NFKC", clean_text(value))
    match = re.fullmatch(
        r"(?P<year>20\d{2}|\d{2})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日",
        text,
    )
    if not match:
        return ""
    year = int(match.group("year"))
    if year < 100:
        year += 2000
    try:
        return datetime(year, int(match.group("month")), int(match.group("day"))).date().isoformat()
    except ValueError:
        return ""


def convert_candidate(item, method, source_priority, prefecture=None):
    prefecture = prefecture or get_default_prefecture()
    title, url = clean_text(item.get("title")), clean_text(item.get("url"))
    if not title or not url or not is_store_news(title, item.get("body_excerpt") or item.get("description", "")):
        return None
    if is_listing_candidate(title, url, item.get("source_url", "")) or is_clearly_outside_yamaguchi(title, item.get("body_excerpt") or item.get("description", ""), prefecture=prefecture):
        return None
    body = clean_text(item.get("body_excerpt") or item.get("description", ""))[:1500]
    # 公共・行政施設は店舗ニュースの主対象外。ホテル・観光施設は別カテゴリで残す。
    if classify_content_type(title, body) == "公共・地域施設":
        return None
    body_categories = detect_categories(body)
    categories = list(dict.fromkeys(
        normalize_categories(item) + detect_categories(title) + body_categories
    ))
    categories = [c for c in categories if c in ALLOWED_CATEGORIES]
    if not categories:
        return None
    area = item.get("area", [])
    if not isinstance(area, list):
        area = [area] if area else []
    date_value = clean_text(item.get("published_date"))
    source_record_type = clean_text(item.get("source_record_type"))
    # Official tenant listings provide an explicit opening_date field. Use that
    # exact structured date first; flattened page text can lose the relationship
    # between a tenant name, its date, and the opening action.
    structured_opening_date = (
        parse_official_opening_date(item.get("opening_date"))
        if source_record_type == "official_shop_listing" else ""
    )
    event_date = structured_opening_date or extract_event_date(title, body, date_value)
    event_date_text = extract_approximate_event_date_text(title, body)
    # 記事公開日は取得元の明示情報だけを使用する。タイトル内の日付は店舗動作日かもしれないため流用しない。
    return {
        "title": title, "url": url, "normalized_url": normalize_url(url),
        "event_date": event_date, "event_date_text": event_date_text,
        "source_name": clean_text(item.get("source_name")), "category": categories,
        "published_date": date_value, "body_excerpt": body,
        "source_record_type": clean_text(item.get("source_record_type")),
        "source_checked_at": clean_text(item.get("source_checked_at") or item.get("checked_at")),
        # Preserve structured fields emitted by official tenant-list collectors.
        "store_name": clean_text(item.get("store_name")),
        "facility_name": clean_text(item.get("facility_name")),
        "industry": clean_text(item.get("industry")),
        "floor": clean_text(item.get("floor")),
        "facility_address": clean_text(item.get("facility_address")),
        "opening_date": clean_text(item.get("opening_date")),
        "collection_method": method, "category_basis": clean_text(item.get("category_basis")),
        "area": area,
        "area_status": clean_text(item.get("area_status")) or "地域は未確認。配信元の対象地域を店舗所在地として扱わない。",
        "source_priority": source_priority,
    }

def exclusion_reason(item, prefecture=None):
    """候補化できなかった理由を監査用に分類する。削除理由ではなく再確認の手掛かり。"""
    title = clean_text(item.get("title"))
    url = clean_text(item.get("url"))
    body = clean_text(item.get("body_excerpt") or item.get("description", ""))
    if not title:
        return "タイトル不足"
    if not url:
        return "記事URL不足"
    if is_listing_candidate(title, url, item.get("source_url", "")):
        return "一覧・カテゴリーページ"
    if is_clearly_outside_yamaguchi(title, body, prefecture=prefecture):
        prefecture_name = clean_text((prefecture or get_default_prefecture()).get("name") or "対象県")
        return prefecture_name + "外と確認"
    content_type = classify_content_type(title, body)
    if content_type == "イベント・催事" or is_event_only_content(title, body):
        return "イベント・催事"
    if content_type in {"宿泊施設", "観光・レジャー", "公共・地域施設"}:
        return content_type + "（サイト対象外）"
    if not is_store_news(title, body):
        return "店舗動作の根拠不足（要再確認）"
    categories = list(dict.fromkeys(
        normalize_categories(item) + detect_categories(title) + detect_categories(body)
    ))
    if not categories:
        return "店舗動作・カテゴリー根拠不足（要再確認）"
    return "候補化条件の不一致（要再確認）"


def audit_excluded(item, method, reason):
    return {
        "title": clean_text(item.get("title")),
        "url": clean_text(item.get("url")),
        "source_url": clean_text(item.get("source_url")),
        "source_name": clean_text(item.get("source_name")),
        "published_date": clean_text(item.get("published_date")),
        "body_excerpt": clean_text(item.get("body_excerpt") or item.get("description", ""))[:1000],
        "collection_method": method,
        "exclusion_reason": reason,
        "content_type": classify_content_type(item.get("title", ""), item.get("body_excerpt") or item.get("description", "")),
        "status": "除外・公開禁止",
    }


def collect_candidates_with_audit(items, method, source_priority, prefecture=None):
    prefecture = prefecture or get_default_prefecture()
    accepted, excluded = [], []
    for item in items:
        candidate = convert_candidate(item, method, source_priority, prefecture=prefecture)
        if candidate:
            accepted.append(candidate)
        else:
            reason = exclusion_reason(item, prefecture=prefecture)
            excluded.append(audit_excluded(item, method, reason))
    return accepted, excluded


def get_official_candidates(prefecture=None):
    prefecture = prefecture or get_default_prefecture()
    data = load_json(OFFICIAL_FILE)
    return [x for item in data.get("candidates", [])
            if (x := convert_candidate(item, "公式サイト", 1, prefecture=prefecture))]

def get_rss_candidates(prefecture=None):
    prefecture = prefecture or get_default_prefecture()
    data = load_json(RSS_FILE)
    return [x for item in data.get("candidates", [])
            if (x := convert_candidate(item, "RSS", 2, prefecture=prefecture))]

def get_freshness(date_value, is_event_date=False):
    parsed = parse_date(date_value)
    if parsed is None:
        return "日付確認が必要", None
    age = (now_jst().date() - parsed.date()).days
    if age < 0:
        # 未来日は1日先でも要確認。店舗動作日と記事公開日の異常を区別する。
        return ("予定日・要確認" if is_event_date else "未来日付・要確認"), age
    age = max(age, 0)
    if age <= RECENT_DAYS:
        return "直近30日", age
    if age <= MAX_DRAFT_AGE_DAYS:
        return "31〜90日前", age
    return "90日より前", age

def get_priority(categories):
    if "閉店" in categories or "新店・開店" in categories:
        return 1
    if "移転" in categories or "リニューアル" in categories:
        return 2
    return 5

def title_fingerprint(title):
    """タイトル比較用。日付・媒体名・記号などを除き、比較しやすくする。"""
    value = clean_text(title).lower()
    value = re.sub(r"20\d{2}[年./-]\d{1,2}[月./-]\d{1,2}日?", " ", value)
    value = re.sub(r"[【】\[\]（）()「」『』〈〉《》・：:／/｜|—―\-〜～…!！?？,.，。]", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value

def event_terms(item):
    """重複判定用の店舗・イベント語。日付や一般的なニュース語は除く。"""
    title = title_fingerprint(item.get("title", ""))
    stop_words = [
        "山口県", "山口市", "宇部市", "下関市", "周南市", "防府市", "岩国市",
        "オープン", "開店", "新店", "新店舗", "新規出店", "グランドオープン",
        "プレオープン", "閉店", "営業終了", "閉業", "店じまい", "移転",
        "リニューアル", "改装", "営業再開", "新規", "のお知らせ", "お知らせ",
        "について", "します", "しました", "予定", "決定", "へ", "が", "で", "に", "の",
    ]
    for word in stop_words:
        title = title.replace(word, " ")
    return re.sub(r"\s+", " ", title).strip()

def same_store_news_candidate(a, b, prefecture=None):
    prefecture = prefecture or get_default_prefecture()
    """同じ店舗・同じ動作日を報じる別媒体記事を統合する。"""
    if not (set(a.get("category", [])) & set(b.get("category", []))):
        return False
    names_a = set(duplicate_store_entity(a.get("title", ""), a.get("body_excerpt", ""), prefecture=prefecture))
    names_b = set(duplicate_store_entity(b.get("title", ""), b.get("body_excerpt", ""), prefecture=prefecture))
    if not names_a or not names_b:
        return False

    exact_name_match = bool(names_a & names_b)
    variant_name_match = bool(
        {normalize_store_name_variant(name) for name in names_a if normalize_store_name_variant(name)}
        & {normalize_store_name_variant(name) for name in names_b if normalize_store_name_variant(name)}
    )
    if not exact_name_match and variant_name_match:
        # 表記ゆれだけで照合する場合は、市町が双方で特定され一致することを必須にする。
        towns_a = set(a.get("municipality_candidates", [])) or set(
            extract_municipality_candidates(a.get("title", ""), a.get("body_excerpt", ""), prefecture=prefecture)
        )
        towns_b = set(b.get("municipality_candidates", [])) or set(
            extract_municipality_candidates(b.get("title", ""), b.get("body_excerpt", ""), prefecture=prefecture)
        )
        municipality_a = clean_text(a.get("municipality", ""))
        municipality_b = clean_text(b.get("municipality", ""))
        if municipality_a and municipality_b:
            same_municipality = municipality_a == municipality_b
        else:
            same_municipality = bool(towns_a and towns_b and (towns_a & towns_b))
        if not same_municipality:
            return False
    elif not exact_name_match:
        return False

    # 公開日が離れていても、店舗動作日が同一なら同じ案件として扱う。
    event_a = clean_text(a.get("event_date", "")) or extract_event_date(
        a.get("title", ""), a.get("body_excerpt", ""), a.get("published_date", "")
    )
    event_b = clean_text(b.get("event_date", "")) or extract_event_date(
        b.get("title", ""), b.get("body_excerpt", ""), b.get("published_date", "")
    )
    if event_a and event_b:
        if event_a != event_b:
            return False
    else:
        date_a = parse_date(a.get("published_date", ""))
        date_b = parse_date(b.get("published_date", ""))
        if not date_a or not date_b or abs((date_a.date() - date_b.date()).days) > 21:
            return False

    # 下書きに市町が確定候補として格納されている場合は、その値を優先する。
    # 記事本文に会見場所・比較対象など別市町が登場しても、店舗所在地の誤抽出で
    # 同一店舗の記事が重複判定から漏れないようにする。
    municipality_a = clean_text(a.get("municipality", ""))
    municipality_b = clean_text(b.get("municipality", ""))
    if municipality_a and municipality_b:
        if municipality_a != municipality_b:
            return False
    else:
        towns_a = set(a.get("municipality_candidates", [])) or set(
            extract_municipality_candidates(a.get("title", ""), a.get("body_excerpt", ""))
        )
        towns_b = set(b.get("municipality_candidates", [])) or set(
            extract_municipality_candidates(b.get("title", ""), b.get("body_excerpt", ""))
        )
        if towns_a and towns_b and not (towns_a & towns_b):
            return False
    return True


def same_event(a, b):
    """誤統合を避け、明確に同じニュースと判断できる場合だけ統合する。"""

    categories_a = set(a.get("category", []))
    categories_b = set(b.get("category", []))

    # カテゴリーが異なるニュースは統合しない
    if categories_a and categories_b and not (categories_a & categories_b):
        return False

    title_a = title_fingerprint(a.get("title", ""))
    title_b = title_fingerprint(b.get("title", ""))

    if not title_a or not title_b:
        return False

    # タイトルの完全一致だけでは同一案件と判断しない。
    # 店舗名などの主要語が十分に一致する場合に限って統合する。
    terms_a = event_terms(a)
    terms_b = event_terms(b)

    if len(terms_a) < 6 or len(terms_b) < 6:
        return False

    # 店舗名などの主要語が一致する場合に限定する
    if terms_a == terms_b:
        return True

    return False

def merge_candidates(items, prefecture=None):
    prefecture = prefecture or get_default_prefecture()
    """URL一致、または店舗名・動作日・市町が一致する候補だけを統合する。"""
    merged_items = []
    for item in items:
        normalized = item.get("normalized_url") or normalize_url(item.get("url", ""))
        if not normalized:
            continue
        candidate = item.copy()
        candidate["normalized_url"] = normalized
        candidate["source_urls"] = [{
            "source_name": candidate.get("source_name", ""),
            "url": candidate.get("url", ""),
        }]
        match_index = None
        for index, old in enumerate(merged_items):
            old_urls = {old.get("normalized_url", "")}
            old_urls.update(
                normalize_url(s.get("url", ""))
                for s in old.get("source_urls", [])
            )
            same_source_url = normalized in old_urls
            if same_source_url:
                # Official facility listing pages can contain many different tenants
                # under one URL. Never merge two records when both expose distinct,
                # explicit store identities, even if their listing URL is identical.
                candidate_identity = extract_explicit_store_identity(
                    candidate.get("title", ""), candidate.get("body_excerpt", ""), prefecture=prefecture
                )
                old_identity = extract_explicit_store_identity(
                    old.get("title", ""), old.get("body_excerpt", ""), prefecture=prefecture
                )
                candidate_name = clean_text(candidate_identity.get("store_name", ""))
                old_name = clean_text(old_identity.get("store_name", ""))
                candidate_names = {candidate_name} if candidate_name else set()
                old_names = {old_name} if old_name else set()
                if candidate_names and old_names:
                    candidate_variants = {
                        normalize_store_name_variant(name)
                        for name in candidate_names
                        if normalize_store_name_variant(name)
                    }
                    old_variants = {
                        normalize_store_name_variant(name)
                        for name in old_names
                        if normalize_store_name_variant(name)
                    }
                    if not (candidate_names & old_names) and not (candidate_variants & old_variants):
                        continue
            if same_source_url or same_event(candidate, old) or same_store_news_candidate(candidate, old, prefecture=prefecture):
                match_index = index
                break
        if match_index is None:
            merged_items.append(candidate)
            continue

        old = merged_items[match_index]
        if candidate.get("source_priority", 2) < old.get("source_priority", 2):
            preferred, other = candidate, old
        else:
            preferred, other = old, candidate
        combined = preferred.copy()
        combined["category"] = list(dict.fromkeys(
            preferred.get("category", []) + other.get("category", [])
        ))
        combined["area"] = list(dict.fromkeys(
            preferred.get("area", []) + other.get("area", [])
        ))
        if len(other.get("body_excerpt", "")) > len(combined.get("body_excerpt", "")):
            combined["body_excerpt"] = other.get("body_excerpt", "")
            combined["body_excerpt_method"] = other.get("body_excerpt_method", "")
        if not combined.get("published_date") and other.get("published_date"):
            combined["published_date"] = other.get("published_date", "")
        sources = []
        for source in preferred.get("source_urls", []) + other.get("source_urls", []):
            if source.get("url") and source.get("url") not in [x.get("url") for x in sources]:
                sources.append(source)
        combined["source_urls"] = sources
        combined["duplicate_sources_count"] = len(sources)
        merged_items[match_index] = combined
    return merged_items

def classify_content_type(title, body_excerpt=''):
    '''見出しを優先し、見出しだけで判定できない場合に本文も使って分類する。'''
    title_text = clean_text(title)
    body_text = clean_text(body_excerpt)

    # 単発イベント・催事は、会場に店舗名が含まれていても店舗の開閉店情報と分ける。
    if is_event_only_content(title_text, body_text):
        return 'イベント・催事'

    def classify_text(text):
        if not text:
            return 'その他施設・サービス（要確認）'

        public = [
            'ハローワーク', '郵便局', '市役所', '町役場', '村役場', '県庁', '図書館',
            '公民館', '公共施設', '公共サービス', '行政窓口', '支所', '出張所',
            '地域交流センター', 'コミュニティセンター', '税務署', '年金事務所',
            '警察署', '交番', '消防署', '小学校', '中学校', '高校', '大学校',
            '市民会館', '文化会館', '郷土館', '博物館', '美術館', '資料館',
            '体育館', '運動公園', '公共プール', '道の駅', '親水広場',
            '交流拠点施設', '地域交流拠点', 'メモリアル館', 'まちライブラリー',
        ]
        if any(word in text for word in public):
            # 施設内の個別テナント開店は店舗ニュースとして残す。
            tenant_markers = ['店', '店舗', 'カフェ', '飲食店', 'レストラン', '美容室', 'サロン', '専門店', 'ショップ']
            movement_markers = ['オープン', '開店', '開業', '出店', '閉店', '営業終了', '移転', 'リニューアル']
            if not (any(word in text for word in tenant_markers) and any(word in text for word in movement_markers)):
                return '公共・地域施設'
        if '拠点' in text and any(word in text for word in ['市民共創', 'シティープロモーション', '市民自ら', '地域の魅力を発信']):
            return '公共・地域施設'

        lodging = ['ホテル', '旅館', '宿泊施設', '民宿', '民泊', 'ゲストハウス', 'ペンション', 'コテージ', '簡易宿所', '東横イン', 'ライダーズハウス']
        if any(word in text for word in lodging):
            return '宿泊施設'
        leisure = [
            '観光農園', 'キャンプ場', '遊園地', '観光施設', 'レジャー', 'テーマパーク',
            '観光牧場', '果樹園', '体験農園', '観光スポット', '観光名所', '動物園',
            '水族館', '植物園', '遊覧船', '展望台', 'スキー場', 'ゴルフ場',
            '屋内遊び場', '屋内型遊び場', '屋内型プレイグラウンド',
            'プレイグラウンド', '室内遊び場', 'キッズパーク', 'アミューズメント施設',
            '昆虫王国', 'サファリ', '観光センター', '観光拠点', '遊びのひゃっかてん',
            'ライダーズハウス', 'カラオケボックス', 'カラオケ店', 'カラオケ',
        ]
        if any(word in text for word in leisure):
            return '観光・レジャー'
        commercial = [
            '店', '店舗', 'カフェ', '喫茶', '飲食店', 'レストラン', 'スーパー', 'ショッピング',
            '商業施設', '家電', '美容室', 'サロン', 'ドラッグストア', 'コンビニ',
            '書店', 'アパレル', '衣料', '雑貨', '専門店', '飲食', 'ピラティス',
            'スタジオ', 'STUDIO', 'studio', 'フィットネス', 'ジム', '教室',
            'スクール', '体操', 'ショップ', 'ストア', 'ベーカリー', 'パン店',
        ]
        construction = [
            '工務店', '建設会社', '建築会社', '土木会社', '施工会社',
            'リフォーム会社', '設備工事会社', '塗装会社', '解体業者',
        ]
        # 「工務店」の「店」が一般店舗キーワードに一致するため、
        # 工事業者判定を商業キーワード判定より先に行う。
        if any(word in text for word in construction):
            return '建設・工事業者'
        if any(word in text for word in commercial):
            return '店舗・商業施設'
        return 'その他施設・サービス（要確認）'

    # 見出しに店舗種別が明記されていれば見出しを優先する。
    # 見出しが抽象的で判定できない場合のみ本文へフォールバックする。
    title_type = classify_text(title_text)
    if title_type != 'その他施設・サービス（要確認）':
        return title_type
    return classify_text(body_text)

def is_in_store_scope(item):
    '''店舗情報サイトの対象外となる施設・イベント・非店舗企画を除外する。'''
    title = clean_text(item.get("title", ""))
    body = clean_text(item.get("body_excerpt", ""))
    content_type = classify_content_type(title, body)
    excluded_types = {
        "宿泊施設", "観光・レジャー", "公共・地域施設", "イベント・催事",
        "建設・工事業者",
    }
    if content_type in excluded_types:
        return False

    # Use the headline, not the full page text, to identify an individual tenant.
    # Official facility pages often append generic navigation words such as
    # "ショップ" or "店舗オープン情報" to every article.
    explicit_store_markers = (
        "カフェ", "喫茶", "飲食店", "レストラン", "美容室", "サロン",
        "専門店", "ショップ", "ストア", "スタジオ", "ジム", "スーパー",
        "書店", "ベーカリー", "甘味処", "居酒屋", "ラーメン", "そば店",
        "パン屋", "コンビニ", "薬局", "ドラッグストア", "歯科", "整骨院",
        "クリニック", "教室", "スクール",
    )
    title_has_named_store_type = any(
        marker in title for marker in explicit_store_markers
    )

    # A project/community initiative is not automatically a store. Generic
    # page labels and body navigation must not turn it into one.
    if "プロジェクト" in title and not title_has_named_store_type:
        return False

    # Exclude facility-wide refreshes unless the headline also names a distinct
    # tenant/business type. Ignore generic shop labels in the page body.
    facility_wide_refresh = re.search(
        r"(?:施設全体|館内全体|フロア全体|館全体|DECK\s*PLAZA).{0,30}(?:リフレッシュ|改装|リニューアル)|"
        r"(?:リフレッシュ|改装|リニューアル).{0,30}(?:施設全体|館内全体|フロア全体|館全体|DECK\s*PLAZA)",
        title,
        flags=re.IGNORECASE,
    )
    if facility_wide_refresh and not title_has_named_store_type:
        return False
    return True

def extract_explicit_store_identity(title, body_excerpt, prefecture=None):
    """Extract identity fields only when the source text contains one unambiguous explicit match."""
    prefecture = prefecture or get_default_prefecture()
    prefecture_name = clean_text(prefecture.get("name") or "山口県")
    municipalities = list(prefecture.get("municipalities") or YAMAGUCHI_MUNICIPALITIES)
    title_text = unicodedata.normalize("NFKC", clean_text(title))
    body_text = unicodedata.normalize("NFKC", clean_text(body_excerpt))
    combined = f"{title_text} {body_text}"

    # Parse title and body separately. A uniquely named shop in the headline,
    # directly tied to the movement action, takes precedence over other quoted
    # businesses mentioned as the host facility or neighboring tenant in the body.
    quote_pattern = re.compile(
        r"[「『]([^」』]{2,60})[」』]\s*(?:が|は)?\s*(?:、|,)?\s*"
        r"(?:(?:近日|まもなく|間もなく|今週|来週|今月|来月|"
        r"今春|今夏|今秋|今冬|来春|来夏|来秋|来冬)\s*)?"
        r"(?:(?:(?:20\d{2}年)?\d{1,2}月\d{1,2}日|"
        r"(?:20\d{2}[./-])?\d{1,2}[./-]\d{1,2})"
        r"(?:\s*[（(][月火水木金土日祝]+[）)])?(?:に|から)?\s*)?"
        r"(?:グランド)?(?:オープン|開店|開業|閉店|閉業|営業終了|移転|リニューアル)"
        r"(?:し|いたし|となり)?(?:ました|ます|する予定|予定)?"
    )

    def quoted_movement_names(text):
        names = []
        for match in quote_pattern.finditer(text):
            name = clean_text(match.group(1))
            if name and name not in names:
                names.append(name)
        return names

    title_quoted_names = quoted_movement_names(title_text)
    body_quoted_names = quoted_movement_names(body_text)

    # Headlines often name a branch without Japanese quotation marks.
    # Accept one store-shaped subject before が/は only when the headline
    # explicitly states a store movement action; never guess between two shops.
    unquoted_title_names = []
    title_subject = re.sub(r"^【[^】]+】\s*", "", title_text).strip()
    unquoted_match = re.match(
        r"(?P<name>[^「」『』【】。！？!?]{2,45}?)\s*(?:が|は)\s*"
        r"(?:(?:20\d{2}年)?\d{1,2}月\d{1,2}日|"
        r"(?:20\d{2}[./-])?\d{1,2}[./-]\d{1,2}|"
        r"近日|まもなく|間もなく|今週|来週|今月|来月)?"
        r"[^。！？!?]{0,18}(?:グランド)?"
        r"(?:オープン|開店|開業|閉店|閉業|営業終了|移転|リニューアル)",
        title_subject,
    )
    if unquoted_match:
        name = clean_text(unquoted_match.group("name")).strip(" 、,：:")
        store_shape = re.search(
            r"店|店舗|カフェ|喫茶|書店|薬局|サロン|スタジオ|ジム|スクール|校|"
            r"クリニック|医院|ベーカリー|スーパー|コンビニ|専門店|食堂|レストラン|"
            r"ちゃんめん|軒$",
            name,
        )
        if name and store_shape and not re.search(r"と|、|および|ならびに", name):
            unquoted_title_names.append(name)

    # Some newspaper headlines omit the particle が/は between a branch name
    # and the movement/date (e.g. "ケーズデンキ山口店あす10月29日オープン").
    # Accept only a single store-shaped name immediately followed by an explicit
    # movement verb; do not extract from summaries or multi-store headlines.
    if not unquoted_title_names:
        title_without_prefix = re.sub(
            r"^20\d{2}[年/.-]\d{1,2}[月/.-]\d{1,2}日?(?:\s+\d{1,2}:\d{2})?\s*",
            "",
            title_subject,
        )
        direct_title_match = re.match(
            r"(?P<name>[^「」『』【】。！？!?]{2,45}?"
            r"(?:店|店舗|カフェ|喫茶店|書店|薬局|サロン|スタジオ|ジム|スクール|校|"
            r"クリニック|医院|ベーカリー|スーパー|コンビニ|専門店|食堂|レストラン|ちゃんめん|軒))"
            r"\s*(?:(?:が|は)\s*)?"
            r"(?:(?:あす|明日|きょう|本日)\s*)?"
            r"(?:(?:20\d{2}年)?\d{1,2}月\d{1,2}日"
            r"(?:\s*[（(][月火水木金土日祝]+[）)])?(?:に|から)?\s*)?"
            r"(?:グランド)?(?:オープン|開店|開業|閉店|閉業|営業終了|移転|リニューアル)",
            title_without_prefix,
        )
        if direct_title_match:
            name = clean_text(direct_title_match.group("name")).strip(" 、,：:")
            if name and not re.search(r"と|、|および|ならびに", name):
                unquoted_title_names.append(name)

    # Some local-news articles put the business type before the quoted shop name,
    # then place the opening verb after an address: e.g. 飲食店「店名」（住所）が開店.
    # Capture only when the same sentence also contains a store-movement action.
    business_type_pattern = re.compile(
        r"(?:焼き肉店|焼肉店|居酒屋|ラーメン店|そば店|飲食店|カフェ|喫茶店|"
        r"美容室|美容院|サロン|買取専門店|専門店|書店|薬局|ドラッグストア|"
        r"歯科|整骨院|クリニック|ベーカリー|パン屋|スーパー|コンビニ|"
        r"スタジオ|ジム|教室|スクール)[^「『。]{0,12}[「『]([^」』]{2,60})[」』]"
    )
    movement_pattern = re.compile(
        r"オープン|開店|開業|閉店|閉業|営業終了|移転|リニューアル|営業再開"
    )
    business_type_names = []
    for match in business_type_pattern.finditer(body_text):
        sentence_start = max(
            [body_text.rfind(mark, 0, match.start()) for mark in "。！？!?"] + [-1]
        ) + 1
        following = [
            pos for mark in "。！？!?" if (pos := body_text.find(mark, match.end())) >= 0
        ]
        sentence_end = min(following) if following else len(body_text)
        if not movement_pattern.search(body_text[sentence_start:sentence_end]):
            continue
        name = clean_text(match.group(1))
        # Remove only a parenthetical kana reading, not meaningful shop-name text.
        name = re.sub(r"[（(][ぁ-んァ-ヶー・]+[）)]$", "", name).strip()
        if name and name not in business_type_names:
            business_type_names.append(name)

    # A title-level explicit identity is the strongest signal. If the body
    # contains a longer quoted form that includes the title name (e.g. a full
    # branch name), preserve that longer identity. Unrelated host/neighbor names
    # in the body must not compete with a uniquely identified title shop.
    body_identity_names = list(dict.fromkeys(body_quoted_names + business_type_names))
    title_identity_names = list(dict.fromkeys(title_quoted_names + unquoted_title_names))
    if title_identity_names:
        expanded_title_names = []
        for title_name in title_identity_names:
            expansions = [
                body_name for body_name in body_identity_names
                if title_name in body_name and body_name != title_name
            ]
            if len(expansions) == 1:
                expanded_title_names.append(expansions[0])
            else:
                expanded_title_names.append(title_name)
        explicit_candidates = list(dict.fromkeys(expanded_title_names))
    else:
        explicit_candidates = body_identity_names
    if explicit_candidates:
        candidates = [
            name for name in explicit_candidates
            if not any(name != other and name in other for other in explicit_candidates)
        ]
    else:
        candidates = duplicate_store_entity(title_text, body_text, prefecture=prefecture)
        candidates = list(dict.fromkeys(
            name for name in candidates
            if len(name) >= 2 and name in combined
        ))
    store_name = candidates[0] if len(candidates) == 1 else ""

    municipality_pattern = "|".join(
        re.escape(name) for name in sorted(municipalities, key=len, reverse=True)
    )
    address_pattern = re.compile(
        r"(" + re.escape(prefecture_name) + r"(?P<municipality>" + municipality_pattern +
        r")(?P<rest>[^、。！？!?\s　はがをにでと]{1,40}))"
    )
    address_candidates = []
    for match in address_pattern.finditer(combined):
        address = match.group(1).strip()
        rest = match.group("rest")
        # A city name or broad area alone is not a street address. Require a
        # numeric/block marker so a news mention cannot become a false address.
        if re.search(r"\d|[一二三四五六七八九十]+丁目|番地|番|号", rest):
            if address not in address_candidates:
                address_candidates.append(address)

    address = address_candidates[0] if len(address_candidates) == 1 else ""
    municipality = ""
    if address:
        municipality_match = re.match(
            re.escape(prefecture_name) + r"(" + municipality_pattern + r")", address
        )
        if municipality_match:
            municipality = municipality_match.group(1)

    action_matches = list(re.finditer(
        r"オープン(?!セール|場所|情報|記念|キャンペーン)|開店|開業|出店",
        combined
    ))
    completed_patterns = (
        r"(?:オープン|開店|開業|営業を開始|営業開始)(?:し|いたし|となり)?ました",
        r"(?:オープン|開店|開業)済み",
        r"営業を開始しています",
    )
    planned_patterns = (
        r"(?:オープン|開店|開業|出店)(?:する予定|予定|を予定)",
        r"(?:オープン|開店|開業)します",
        r"\d{1,2}月\d{1,2}日(?:に|から)?(?:オープン|開店|開業)",
    )
    if any(re.search(pattern, combined) for pattern in completed_patterns):
        opening_status_evidence = "実施済み表現あり"
    elif any(re.search(pattern, combined) for pattern in planned_patterns):
        opening_status_evidence = "予定表現あり"
    elif action_matches:
        opening_status_evidence = "動作語のみ・状態不明"
    else:
        opening_status_evidence = "開店表現なし"

    return {
        "store_name": store_name,
        "store_name_candidates": candidates,
        "store_name_extraction_status": (
            "単一候補" if store_name else
            "候補なし" if not candidates else "複数候補・要確認"
        ),
        "address": address,
        "address_candidates": address_candidates,
        "address_extraction_status": (
            "住所形式を抽出" if address else
            "候補なし" if not address_candidates else "複数候補・要確認"
        ),
        "municipality": municipality,
        "identity_evidence_text": combined[:1200],
        "opening_action_evidence": bool(action_matches),
        "opening_status_evidence": opening_status_evidence,
    }


def candidate_freshness(item):
    """候補の情報鮮度を判定する。公開日不明時は店舗動作日を使い、古い情報の通過を防ぐ。"""
    source_record_type = clean_text(item.get("source_record_type"))
    if source_record_type == "official_shop_listing":
        return get_freshness(item.get("event_date", ""), is_event_date=True)
    published_date = clean_text(item.get("published_date", ""))
    if published_date:
        return get_freshness(published_date, is_event_date=False)
    # A missing article date must not make a clearly old opening/closure appear current.
    event_date = clean_text(item.get("event_date", ""))
    if event_date:
        return get_freshness(event_date, is_event_date=True)
    return get_freshness("", is_event_date=False)


def make_draft(item, prefecture=None):
    prefecture = prefecture or get_default_prefecture()
    prefecture_id = str(prefecture.get("id") or "yamaguchi")
    prefecture_name = clean_text(prefecture.get("name") or "山口県")
    municipalities = set(prefecture.get("municipalities") or YAMAGUCHI_MUNICIPALITIES)
    date_value = item.get("published_date", "")
    source_record_type = clean_text(item.get("source_record_type"))
    source_checked_at = clean_text(item.get("source_checked_at") or item.get("checked_at"))
    # 公式一覧は取得日ではなく店舗動作日で鮮度を判定する。
    freshness, age = candidate_freshness(item)
    if source_record_type == "official_shop_listing" and freshness == "直近30日":
        note = "施設公式の新店一覧を今回確認しました。開店日と営業状況は別途確認します。"
    elif freshness == "直近30日":
        note = "直近30日の記事です。掲載前に現在の営業状況を確認してください。"
    elif freshness == "31〜90日前":
        note = "公開から31〜90日経過しています。現在も有効か確認してください。"
    elif freshness == "90日より前":
        note = "90日より前の記事です。新着候補から除外し、必要な場合のみ別途確認してください。"
    elif freshness == "予定日・要確認":
        note = "開店・閉店等の予定日です。予定変更・中止の有無を元記事と公式情報で確認してください。"
    elif freshness == "未来日付・要確認":
        note = "記事公開日などが未来になっています。元記事の日付を確認してください。"
    else:
        note = "公開日を確認できていません。元記事で確認してください。"
    summary = "【公開前の確認事項】店舗名・所在地・開店日または閉店日・現在の営業状況・情報源を確認してください。" + note
    if not date_value and item.get("event_date"):
        if source_record_type == "official_shop_listing":
            summary += " 鮮度は施設公式一覧の確認日時ではなく、店舗の開店・閉店等の日付を基準にしています。"
        else:
            summary += " 鮮度は記事公開日ではなく、本文から抽出した店舗動作日を基準にしています。"
    if item.get("event_date_text"):
        summary += f" 店舗動作日は「{item['event_date_text']}」と記載されていますが、正確な日付は未確認です。"
    if not item.get("body_excerpt"):
        summary += " 元記事の概要を取得できていないため、本文の確認が必要です。"
    url = item["url"]
    identity = extract_explicit_store_identity(
        item.get("title", ""), item.get("body_excerpt", ""), prefecture=prefecture
    )
    # Official facility listings provide explicit tenant identity and a facility
    # address as structured fields. Reuse those fields instead of requiring the
    # generic prose parser to rediscover them from flattened text.
    if source_record_type == "official_shop_listing":
        official_store_name = clean_text(item.get("store_name"))
        official_address = clean_text(item.get("facility_address"))
        official_area = item.get("area", [])
        if isinstance(official_area, list) and len(official_area) == 1:
            official_municipality = clean_text(official_area[0])
        elif isinstance(official_area, str):
            # The official-list collector currently emits a single municipality
            # as a string; accept that exact form without guessing among towns.
            official_municipality = clean_text(official_area)
        else:
            official_municipality = ""
        if (
            len(official_store_name) >= 2
            and len(official_store_name) <= 80
            and official_municipality in municipalities
        ):
            identity["store_name"] = official_store_name
            identity["store_name_candidates"] = [official_store_name]
            identity["store_name_extraction_status"] = "単一候補"
            # The tenant name is a structured field collected from the official
            # facility listing itself; preserve it as auditable identity evidence.
            identity["identity_evidence_text"] = (
                identity.get("identity_evidence_text", "")
                + " 公式施設テナント情報: " + official_store_name
            )[:1200]
        if (
            official_municipality in municipalities
            and official_address.startswith(prefecture_name + official_municipality)
            and re.search(r"\d|[一二三四五六七八九十]+丁目|番地|番|号", official_address)
        ):
            identity["address"] = official_address
            identity["address_candidates"] = [official_address]
            identity["address_extraction_status"] = "住所形式を抽出"
            identity["municipality"] = official_municipality
            identity["identity_evidence_text"] = (
                identity.get("identity_evidence_text", "")
                + " 公式施設アクセス情報: " + official_address
            )[:1200]
    municipality_candidates = extract_municipality_candidates(
        item.get("title", ""), item.get("body_excerpt", ""), prefecture=prefecture
    )
    if identity["municipality"]:
        municipality = identity["municipality"]
        municipality_status = "住所表記から抽出・公式確認前"
        area_status = f"{prefecture_name}を含む住所形式から市町を抽出。公式所在地としての確認は未完了。"
    elif len(municipality_candidates) == 1:
        municipality = municipality_candidates[0]
        municipality_status = "要確認（タイトル・本文から抽出した候補）"
        area_status = "市町名候補を抽出済み。店舗所在地として公開する前に元記事で要確認。"
    elif len(municipality_candidates) > 1:
        municipality = ""
        municipality_status = "要確認（複数の市町名候補）"
        area_status = "複数の市町名候補あり。店舗所在地は元記事で要確認。"
    else:
        municipality = ""
        municipality_status = "要確認（市町名を抽出できず）"
        area_status = "市町名を抽出できず。店舗所在地は元記事で要確認。"
    identity["municipality"] = identity["municipality"] or municipality
    return {
        "id": hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()[:16],
        "prefecture_id": prefecture_id, "prefecture_name": prefecture_name,
        "title": item["title"], "suggested_headline": item["title"],
        "category": item["category"], "priority": get_priority(item["category"]),
        "published_date": date_value, "event_date": clean_text(item.get("event_date")),
        "event_date_text": clean_text(item.get("event_date_text")),
        "source_record_type": source_record_type, "source_checked_at": source_checked_at,
        "freshness": freshness, "age_days": age,
        "area": item.get("area", []), "area_status": area_status,
        "municipality": municipality, "municipality_candidates": municipality_candidates,
        "municipality_group": municipality if municipality else "地域要確認",
        "municipality_status": municipality_status,
        **identity,
        "facility_name": clean_text(item.get("facility_name")),
        "industry": clean_text(item.get("industry")),
        "floor": clean_text(item.get("floor")),
        "facility_address": clean_text(item.get("facility_address")),
        "opening_date": clean_text(item.get("opening_date")),
        "source_name": item.get("source_name", ""), "source_url": url,
        "source_urls": item.get("source_urls", [{"source_name": item.get("source_name", ""), "url": url}]),
        "duplicate_sources_count": item.get("duplicate_sources_count", 1),
        "body_excerpt": item.get("body_excerpt", ""), "body_excerpt_method": item.get("body_excerpt_method", ""), "draft_summary": summary,
        "relevance": "店舗ニュース候補・要確認",
        "content_type": classify_content_type(item.get("title", ""), item.get("body_excerpt", "")),
        "collection_method": item.get("collection_method", ""),
        "status": "未確認・公開禁止", "created_at": now_jst().isoformat(),
    }

def assign_unique_draft_ids(drafts, published_articles=None):
    """Keep IDs stable, but never let a new candidate reuse another published store's ID."""
    published_by_id = {
        str(article.get("id")): article
        for article in (published_articles or [])
        if isinstance(article, dict) and article.get("id")
    }
    seen_legacy_ids = set()
    used_ids = set()

    def same_store_event(left, right):
        def identity(article):
            return (
                unicodedata.normalize("NFKC", clean_text(article.get("store_name"))).casefold(),
                clean_text(article.get("municipality")),
                clean_text(article.get("event_date"))[:10],
            )
        left_key, right_key = identity(left), identity(right)
        return all(left_key) and left_key == right_key

    for draft in drafts:
        legacy_id = str(draft.get("id") or "")
        if not legacy_id:
            continue
        published_match = published_by_id.get(legacy_id)
        collides_with_published = (
            published_match is not None and not same_store_event(draft, published_match)
        )
        duplicate_in_batch = legacy_id in seen_legacy_ids
        seen_legacy_ids.add(legacy_id)

        if not collides_with_published and not duplicate_in_batch and legacy_id not in used_ids:
            used_ids.add(legacy_id)
            continue

        identity_key = "|".join((
            clean_text(draft.get("store_name")),
            clean_text(draft.get("municipality")),
            clean_text(draft.get("event_date")),
            clean_text(draft.get("title")),
        ))
        if not identity_key.strip("|"):
            identity_key = clean_text(draft.get("body_excerpt"))[:300]
        salt = 0
        while True:
            suffix = identity_key if salt == 0 else f"{identity_key}|{salt}"
            candidate_id = hashlib.sha256(
                (legacy_id + "|" + suffix).encode("utf-8")
            ).hexdigest()[:16]
            if candidate_id not in used_ids and candidate_id not in published_by_id and candidate_id not in seen_legacy_ids:
                break
            salt += 1
        draft["id"] = candidate_id
        used_ids.add(candidate_id)
    return drafts


def sort_key(item):
    order = {"直近30日": 0, "31〜90日前": 1, "予定日・要確認": 2, "日付確認が必要": 3, "未来日付・要確認": 4, "90日より前": 5}
    date = parse_date(item.get("published_date", ""))
    # Keep newer articles ahead of priority; priority only breaks date ties.
    return (order.get(item.get("freshness", ""), 5),
            -(date.timestamp() if date else 0),
            item.get("priority", 5), item.get("title", ""))

def duplicate_fingerprint(draft):
    """重複確認用のタイトル判定。記事は削除しない。"""
    title = (draft.get("title") or "").lower()
    title = re.sub(r"^\s*\d{4}[年/.-]\d{1,2}[月/.-]\d{0,2}[^ ]*\s*", "", title)
    title = re.sub(r"【[^】]*】", " ", title)
    title = re.sub(r"\[[^\]]*\]", " ", title)
    title = re.sub(
        r"(開店|新店|閉店|移転|リニューアル|オープン|営業再開|営業終了|情報|まとめ)",
        " ",
        title,
    )
    title = re.sub(r"[^\wぁ-んァ-ヶ一-龠]", "", title)
    return title[:100]


def duplicate_store_entity(title, body_excerpt="", prefecture=None):
    """タイトル・本文から重複確認に使う店舗名候補を抽出する。"""
    prefecture = prefecture or get_default_prefecture()
    prefecture_name = clean_text(prefecture.get("name") or "山口県")
    municipalities = list(prefecture.get("municipalities") or YAMAGUCHI_MUNICIPALITIES)
    title_text = unicodedata.normalize("NFKC", clean_text(title))
    body_text = unicodedata.normalize("NFKC", clean_text(body_excerpt))

    title_text = re.sub(
        r"^\s*20\d{2}[年/.-]\d{1,2}[月/.-]\d{1,2}日?"
        r"(?:\s+\d{1,2}:\d{2})?\s*",
        "",
        title_text,
    )
    title_text = re.sub(r"【[^】]*】|\[[^\]]*\]", " ", title_text)

    candidates = []

    # 「ロフト」オープンなど、動作表現に隣接する引用店舗名
    for match in re.finditer(r"[「『]([^」』]{2,20})[」』]", title_text):
        nearby = title_text[max(0, match.start() - 12):match.end() + 18]
        if re.search(
            r"オープン|開店|開業|出店|閉店|移転|リニューアル",
            nearby,
        ):
            candidates.append(match.group(1))

    # 店名の直後に所在地が続く本文表現を優先して抽出
    store_chars = r"A-Za-z0-9一-龯ぁ-んァ-ヶー・＆&"
    municipality_pattern = "|".join(
        re.escape(name) for name in sorted(municipalities, key=len, reverse=True)
    )
    for text in (title_text, body_text):
        for match in re.finditer(
            rf"([{store_chars}]{{2,20}}店)[（(](?:{re.escape(prefecture_name)})?(?:{municipality_pattern})",
            text,
        ):
            token = match.group(1)
            for town in municipalities:
                if token.endswith(town + "店"):
                    token = token[:-(len(town) + 1)]
                    break
            if len(token) >= 2:
                candidates.append(token)

    # 助詞・句読点で区切った短い語句から「○○店」を抽出する。
    # 文全体を店舗名として扱わず、記事ごとの前置き表現を避ける。
    separators = r"[、。！？!?（）()\[\]「」『』\s　はがをにでとのへもや]"
    for text in (title_text, body_text):
        for segment in re.split(separators, text):
            segment = segment.strip("・：:／/｜|—―-〜～…")
            match = re.search(rf"([{store_chars}]{{2,20}}店)$", segment)
            if not match:
                continue
            token = match.group(1)
            for town in municipalities:
                if token.endswith(town + "店"):
                    token = token[:-(len(town) + 1)]
                    break
            if len(token) >= 2:
                candidates.append(token)

    # 「生活雑貨専門店ロフトが開店」など、業態語＋ブランド名の見出しを扱う。
    for text in (title_text, body_text):
        for match in re.finditer(
            rf"(?:生活雑貨|雑貨|家具|家電|衣料品|紳士服|婦人服|インテリア|スポーツ用品)?専門店"
            rf"([{store_chars}]{{2,12}}?)(?=が|は|（|\(|[、。\s　])",
            text,
        ):
            brand = match.group(1).strip()
            if len(brand) >= 2:
                candidates.append(brand)

    # 「にロフトがオープン」など、ブランド名＋動作表現を抽出する。
    for text in (title_text, body_text):
        for match in re.finditer(
            rf"(?:に|で)\s*([{store_chars}]{{2,12}}?)(?:が|は)(?:新規)?(?:オープン|開店|開業|出店)",
            text,
        ):
            brand = match.group(1).strip()
            if len(brand) >= 2:
                candidates.append(brand)

    # 「生活雑貨専門店ロフト（東京都）」等は業態語を除いてブランド名を取る。
    for match in re.finditer(
        rf"([{store_chars}]{{2,24}})[（(]東京都",
        body_text,
    ):
        token = match.group(1)
        token = re.sub(
            r"^(?:生活雑貨|雑貨|家具|家電|衣料品|紳士服|婦人服|"
            r"インテリア|スポーツ用品)?専門店",
            "",
            token,
        )
        token = token.strip()
        if len(token) >= 2:
            candidates.append(token)

    # 文の形が異なる記事でも、本文・見出しに同じ店名が明記されていれば候補に含める。
    # 「大丸下関店（下関市…）」のような所在地併記を優先し、店名本体を抽出する。
    for text in (title_text, body_text):
        for match in re.finditer(
            rf"([{store_chars}]{{2,20}}店)(?=[（(]|は|が|を|に|で|、|。|\s|$)",
            text,
        ):
            token = match.group(1)
            # 「来夏閉店の大丸下関店」「発表した大丸下関店」のような
            # 前置きが店名に混入しないよう、直近の述語・助詞以降を採用する。
            token = re.split(
                r"(?:発表した|発表|営業終了する|営業終了|閉店する|閉店|閉館|"
                r"位置する|所在する|立地する|来夏|今夏|来年|今年|の|を|は|が|で|に)",
                token,
            )[-1]
            for town in municipalities:
                if token.endswith(town + "店"):
                    token = token[:-(len(town) + 1)]
                    break
            if len(token) >= 2:
                candidates.append(token)

    # 記号・空白を正規化し、短すぎる候補や一般語を除外
    generic = {"店舗", "専門店", "衣料品店", "飲食店", "小売店", "販売店", "雑貨店"}
    normalized = []
    for name in candidates:
        name = re.sub(r"\s+", "", name).strip("・、。")
        if len(name) >= 2 and name not in generic and name not in normalized:
            normalized.append(name)

    return normalized


def normalize_store_name_variant(name):
    """表記差を限定的に正規化。店名の意味語や支店名は削除しない。"""
    value = unicodedata.normalize("NFKC", clean_text(name)).casefold()
    value = re.sub(r"[\\s・･　_‐‑‒–—―-]+", "", value)
    # Cafe青空 / カフェ青空 のような先頭業態表記だけを同一視する。
    value = re.sub(r"^(?:cafe|カフェ)", "", value, count=1)
    return value if len(value) >= 2 else ""


def same_store_duplicate(a, b):
    """同じ店舗・同じ動作日・同じ市町の重複候補を検出する。"""
    return same_store_news_candidate(a, b)


OFFICIAL_STORE_SOURCE_DOMAINS = {
    "aeontown.co.jp", "hoshiplaza.co.jp", "seamall.jp", "sunpark.co.jp",
    "tokuyamadeck.com", "yayoiken.com", "koshidakaholdings.co.jp",
    "mrk09.co.jp", "watts-jp.com", "ps-glow.com", "ys-holdings.co.jp",
    "trial-net.co.jp", "shimamura.gr.jp", "s-birthday.com",
    "saizeriya.co.jp", "loft.co.jp", "24028.jp", "izumi.jp",
}


def is_official_store_source_url(url):
    try:
        parsed = urlsplit(clean_text(url))
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return parsed.scheme == "https" and any(
        host == domain or host.endswith("." + domain)
        for domain in OFFICIAL_STORE_SOURCE_DOMAINS
    )


def classify_source_reliability(source_name, source_url=""):
    """登録済み媒体名または確認済み公式ドメインで分類。媒体名だけで店舗公式と誤認しない。"""
    name = clean_text(source_name)
    if is_official_store_source_url(source_url):
        return {
            "level": "店舗・商業施設の公式情報",
            "rank": 3,
            "note": "許可済みの店舗・商業施設公式ドメインによる一次情報。開店日・住所・店舗名・本文・現況は別途検証。",
        }
    if name == "山口県公式・報道発表":
        return {
            "level": "公的機関の公式情報（店舗公式とは別）",
            "rank": 2,
            "note": "公的機関の発表。店舗自身の公式発表とは限らないため店舗情報は別途確認。",
        }
    if name in {"山口宇部経済新聞", "号外NET 山口市・防府市",
                "号外NET 宇部市・山陽小野田市", "山口新聞 開店・閉店一覧"}:
        return {
            "level": "地域報道・編集媒体",
            "rank": 2,
            "note": "二次情報。記事内容を確認し、可能なら店舗・運営会社の公式発表で裏取り。",
        }
    if name == "開店閉店.com 山口カテゴリ":
        return {
            "level": "店舗情報投稿・集約サイト",
            "rank": 1,
            "note": "投稿・集約情報として扱い、店舗公式情報または別の独立した情報源で裏取り。",
        }
    return {
        "level": "情報源未分類",
        "rank": 0,
        "note": "登録済みの信頼区分がないため、発信主体と根拠を人手で確認。",
    }


SOURCE_DOMAIN_ALLOWLIST = {
    "山口県公式・報道発表": ("pref.yamaguchi.lg.jp",),
    "山口宇部経済新聞": ("yamaguchi.keizai.biz",),
    "号外NET 山口市・防府市": ("yamaguchi-hofu.goguynet.jp",),
    "号外NET 宇部市・山陽小野田市": ("ube-sanyoonoda.goguynet.jp",),
    "山口新聞 開店・閉店一覧": ("yama.minato-yamaguchi.co.jp",),
    "開店閉店.com 山口カテゴリ": ("kaiten-heiten-24.com", "kaiten-heiten.com"),
}


def source_url_domain_mismatches(source_name, source_urls):
    """既知の配信元名と記事URLのホストが明確に食い違う場合だけ警告する。"""
    expected = SOURCE_DOMAIN_ALLOWLIST.get(clean_text(source_name))
    if not expected:
        return []
    mismatches = []
    rows = source_urls if isinstance(source_urls, list) else []
    for row in rows:
        if not isinstance(row, dict):
            continue
        url = clean_text(row.get("url"))
        if not url:
            continue
        try:
            parsed = urlsplit(url)
            host = (parsed.hostname or "").lower().rstrip(".")
        except ValueError:
            host = ""
        if parsed.scheme not in {"http", "https"} or not host:
            mismatches.append(url)
            continue
        if not any(host == domain or host.endswith("." + domain) for domain in expected):
            mismatches.append(url)
    return mismatches


def source_reliability_for_sources(source_name, source_urls, primary_url=""):
    """主出典の信頼区分で公開可否を判定し、補助出典は参考情報として記録する。"""
    rows = source_urls if isinstance(source_urls, list) else []
    pairs = [
        (clean_text(row.get("source_name")), clean_text(row.get("url")))
        for row in rows if isinstance(row, dict)
    ]
    if source_name and not any(
        name == clean_text(source_name) and url == clean_text(primary_url)
        for name, url in pairs
    ):
        pairs.append((clean_text(source_name), clean_text(primary_url)))
    if not pairs:
        pairs = [("", clean_text(primary_url))]
    classified = [
        {"source_name": name, "source_url": url, **classify_source_reliability(name, url)}
        for name, url in pairs
    ]
    primary_url_normalized = normalize_url(clean_text(primary_url)) if primary_url else ""
    official_secondary_sources = [
        row for row in classified
        if row["rank"] == 3
        and row["source_url"]
        and normalize_url(row["source_url"]) != primary_url_normalized
    ]
    primary = classify_source_reliability(clean_text(source_name), clean_text(primary_url))
    return {
        "level": primary["level"],
        "sources": classified,
        "primary_source_rank": primary["rank"],
        "has_unclassified": primary["rank"] == 0,
        "has_low_reliability": primary["rank"] == 1,
        "has_secondary_only": primary["rank"] < 3,
        # Official secondary sources are surfaced for reviewer prioritization only.
        # They never upgrade the primary source or relax publication gates.
        "has_official_secondary": bool(official_secondary_sources),
        "official_secondary_sources": official_secondary_sources,
        "note": primary["note"],
    }


def annotate_review_flags(drafts):
    """重複候補と確認事項を記録する。自動削除はしない。"""
    groups = {}
    for draft in drafts:
        fingerprint = duplicate_fingerprint(draft)
        if len(fingerprint) >= 4:
            key = (fingerprint, tuple(sorted(draft.get("category", []))))
            groups.setdefault(key, []).append(draft)

    # 見出しの表現が異なる同一店舗ニュースも、店舗名・市町・カテゴリ・日付で保守的に検知する。
    entity_groups = []
    adjacency = {i: set() for i in range(len(drafts))}

    for i in range(len(drafts)):
        for j in range(i + 1, len(drafts)):
            if same_store_duplicate(drafts[i], drafts[j]):
                adjacency[i].add(j)
                adjacency[j].add(i)

    visited = set()

    for i in range(len(drafts)):
        if i in visited or not adjacency[i]:
            continue

        stack = [i]
        component = []
        visited.add(i)

        while stack:
            current = stack.pop()
            component.append(drafts[current])

            for neighbor in adjacency[current]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    stack.append(neighbor)

        if len(component) >= 2:
            entity_groups.append(component)

    seen_group_ids = {
        frozenset(x.get("id", "") for x in group)
        for group in groups.values() if len(group) >= 2
    }
    for group in entity_groups:
        key = frozenset(x.get("id", "") for x in group)
        if key not in seen_group_ids:
            groups[("store_entity", tuple(sorted(key)))] = group
            seen_group_ids.add(key)

    duplicate_group_count = 0
    duplicate_candidate_count = 0

    for group in groups.values():
        if len(group) < 2:
            continue

        duplicate_group_count += 1
        group_id = hashlib.sha256(
            "|".join(sorted(x.get("id", "") for x in group)).encode("utf-8")
        ).hexdigest()[:10]

        for draft in group:
            draft["duplicate_review"] = "重複の可能性・要確認"
            draft["duplicate_group_id"] = group_id
            draft["duplicate_candidate_ids"] = [
                x.get("id", "") for x in group if x is not draft
            ]
            duplicate_candidate_count += 1

    quality_counts = {}
    for draft in drafts:
        # Keep manually assigned review warnings; automated checks add to them.
        manual_flags = draft.get("review_flags", [])
        if not isinstance(manual_flags, list):
            manual_flags = []
        flags = [str(flag) for flag in manual_flags if str(flag).strip()]

        if not draft.get("source_url") and not draft.get("source_urls"):
            flags.append("情報源URLなし")
        source_quality = source_reliability_for_sources(
            draft.get("source_name", ""), draft.get("source_urls", []),
            draft.get("source_url", "")
        )
        domain_mismatches = source_url_domain_mismatches(
            draft.get("source_name", ""), draft.get("source_urls", [])
        )
        if domain_mismatches:
            flags.append("情報源名とURLドメインが不一致")
            draft["source_domain_mismatch_urls"] = domain_mismatches
        else:
            draft["source_domain_mismatch_urls"] = []
        draft["source_reliability"] = source_quality["level"]
        draft["source_reliability_details"] = source_quality["sources"]
        draft["source_reliability_note"] = source_quality["note"]
        draft["official_secondary_sources"] = source_quality["official_secondary_sources"]
        if source_quality["has_official_secondary"] and source_quality["has_secondary_only"]:
            flags.append("公式補助出典あり・主出典未確認")
        if source_quality["has_unclassified"]:
            flags.append("情報源が未分類")
        if source_quality["has_low_reliability"]:
            flags.append("情報源が低信頼・要裏取り")
        if source_quality["has_secondary_only"]:
            flags.append("店舗・運営元の一次情報未確認")
        if not draft.get("body_excerpt"):
            flags.append("本文抜粋なし")
        if not clean_text(draft.get("store_name", "")):
            flags.append("店舗名未特定")
        if draft.get("content_type") == "その他施設・サービス（要確認）":
            flags.append("対象業種未判定")
        if not draft.get("published_date"):
            if draft.get("source_record_type") == "official_shop_listing":
                if not draft.get("source_checked_at"):
                    flags.append("公式一覧の確認日時未取得")
            else:
                flags.append("公開日未確認")
        if not draft.get("event_date") and not draft.get("event_date_text"):
            flags.append("開店・閉店等の日付未確認")
        date_context_flags = event_date_review_flags(
            draft.get("title", ""), draft.get("body_excerpt", ""),
            draft.get("event_date", ""), draft.get("published_date", ""),
        )
        flags.extend(date_context_flags)
        flags.extend(ambiguous_event_date_flags(
            draft.get("title", ""), draft.get("body_excerpt", "")
        ))
        flags.extend(municipality_conflict_flags(
            draft.get("title", ""), draft.get("body_excerpt", "")
        ))
        body_excerpt = clean_text(draft.get("body_excerpt", ""))
        movement_evidence = re.search(
            r"オープン|開店|開業|出店|閉店|閉業|営業終了|営業を終了|移転|リニューアル|改装オープン|営業再開",
            body_excerpt,
        )
        if body_excerpt and not movement_evidence:
            flags.append("本文で店舗動作を確認できず")
        title_categories = set(draft.get("category", [])) or set(detect_categories(draft.get("title", "")))
        body_categories = set(detect_categories(body_excerpt))
        if title_categories and body_categories and not (title_categories & body_categories):
            flags.append("見出しと本文の店舗動作が不一致")
        if len(draft.get("municipality_candidates", [])) > 1:
            flags.append("市町候補が複数")
        elif not draft.get("municipality"):
            flags.append("市町未特定")
        if draft.get("freshness") == "未来日付・要確認":
            flags.append("未来日付")
        if draft.get("duplicate_review"):
            flags.append("重複の可能性・要確認")

        draft["review_flags"] = list(dict.fromkeys(flags))
        critical_flags = {"情報源URLなし", "未来日付", "市町候補が複数"}
        missing_information_flags = {
            "本文抜粋なし", "店舗名未特定", "対象業種未判定",
            "公開日未確認", "公式一覧の確認日時未取得",
            "開店・閉店等の日付未確認", "市町未特定",
            "本文で店舗動作を確認できず", "見出しと本文の店舗動作が不一致",
            "予定日経過・実施確認", "実施表現と公開日が不一致",
            "実施表現と未来日付が不一致", "複数日付・対象日確認",
            "見出しと本文の市町が不一致", "情報源が未分類",
            "情報源が低信頼・要裏取り", "店舗・運営元の一次情報未確認",
            "情報源名とURLドメインが不一致", "店舗名未特定", "対象業種未判定",
        }
        if draft.get("manual_hold"):
            draft["review_priority"] = "要優先確認"
        elif any(flag in critical_flags for flag in flags):
            draft["review_priority"] = "要優先確認"
        elif "重複の可能性・要確認" in flags:
            draft["review_priority"] = "重複確認"
        elif "公式補助出典あり・主出典未確認" in flags:
            draft["review_priority"] = "公式補助出典あり・優先確認"
        elif any(flag in missing_information_flags for flag in flags):
            draft["review_priority"] = "情報不足・保留"
        elif flags:
            draft["review_priority"] = "確認推奨"
        else:
            draft["review_priority"] = "基本項目あり・内容確認は必要"

        hold_flags = {
            "情報源URLなし", "本文抜粋なし", "公開日未確認",
            "開店・閉店等の日付未確認", "市町候補が複数",
            "市町未特定", "未来日付", "予定情報・要確認", "重複の可能性・要確認",
            "本文で店舗動作を確認できず", "見出しと本文の店舗動作が不一致",
            "予定日経過・実施確認", "実施表現と公開日が不一致",
            "実施表現と未来日付が不一致", "複数日付・対象日確認",
            "見出しと本文の市町が不一致", "情報源が未分類",
            "情報源が低信頼・要裏取り", "店舗・運営元の一次情報未確認",
            "店舗名未特定", "対象業種未判定",
        }
        if draft.get("manual_hold"):
            draft["review_bucket"] = "確認待ち"
        elif draft.get("freshness") not in {"直近30日", "31〜90日前"}:
            draft["review_bucket"] = "確認待ち"
        elif any(flag in hold_flags for flag in flags):
            draft["review_bucket"] = "確認待ち"
        elif draft.get("content_type") == "その他施設・サービス（要確認）":
            draft["review_bucket"] = "確認待ち"
        else:
            draft["review_bucket"] = "通常候補（要確認）"

        if "対象業種未判定" in flags:
            draft["review_bucket_detail"] = "対象業種確認・保留"
        elif "店舗名未特定" in flags or "市町未特定" in flags or "市町候補が複数" in flags:
            draft["review_bucket_detail"] = "店舗情報不足・保留"
        elif "公開日未確認" in flags or "公式一覧の確認日時未取得" in flags:
            draft["review_bucket_detail"] = "公開日確認・保留"
        elif "店舗・運営元の一次情報未確認" in flags:
            draft["review_bucket_detail"] = "一次情報待ち・保留"
        elif draft.get("freshness") == "31〜90日前":
            draft["review_bucket_detail"] = "鮮度再確認・保留"
        elif draft.get("review_bucket") == "通常候補（要確認）":
            draft["review_bucket_detail"] = "通常候補・最終確認待ち"
        else:
            draft["review_bucket_detail"] = "個別確認・保留"

        draft["status"] = "未確認・公開禁止"

        for flag in flags:
            quality_counts[flag] = quality_counts.get(flag, 0) + 1

    return {
        "duplicate_group_count": duplicate_group_count,
        "duplicate_candidate_count": duplicate_candidate_count,
        "review_flag_counts": dict(sorted(quality_counts.items())),
        "review_note": "重複は候補表示のみで自動削除しません。全記事は未確認・公開禁止です。",
    }

def add_manual_candidates(drafts, manual_candidates, published_articles=None, prefecture=None):
    prefecture = prefecture or get_default_prefecture()
    """手動調査候補を審査専用データへ追加。公開済み・重複・期限切れは除外する。"""
    published_articles = published_articles or []
    seen_ids = {str(row.get("id", "")) for row in drafts}
    seen_urls = {normalize_url(row.get("source_url", "")) for row in drafts}
    published_urls = {
        normalize_url(row.get("source_url", ""))
        for row in published_articles if row.get("source_url")
    }
    added = 0
    for original in manual_candidates:
        if not isinstance(original, dict):
            continue
        candidate = dict(original)
        candidate_id = str(candidate.get("id", "")).strip()
        source_url = normalize_url(candidate.get("source_url", ""))
        if not candidate_id or not source_url:
            continue
        if candidate.get("status") != "未確認・公開禁止":
            raise ValueError(f"Manual candidate must remain unpublished: {candidate_id}")
        if candidate_id in seen_ids or source_url in seen_urls or source_url in published_urls:
            continue
        if not normalize_categories(candidate):
            continue

        # URLが異なっても、同じ店舗・同じ動作日・同じ市町の案件なら既存候補へ出典を追加する。
        # 類似度だけでの統合は行わず、既存の保守的な同一案件判定を再利用する。
        matching_draft = next(
            (row for row in drafts if same_store_news_candidate(candidate, row, prefecture=prefecture)),
            None,
        )
        if matching_draft:
            sources = matching_draft.get("source_urls", [])
            if not isinstance(sources, list):
                sources = []
            source_entries = list(sources)
            for entry in candidate.get("source_urls", []):
                if not isinstance(entry, dict):
                    continue
                entry_url = normalize_url(entry.get("url", ""))
                if entry_url and all(
                    normalize_url(x.get("url", "")) != entry_url
                    for x in source_entries if isinstance(x, dict)
                ):
                    source_entries.append(entry)
            if all(
                normalize_url(x.get("url", "")) != source_url
                for x in source_entries if isinstance(x, dict)
            ):
                source_entries.append({
                    "source_name": candidate.get("source_name", ""),
                    "url": source_url,
                })
            matching_draft["source_urls"] = source_entries
            matching_draft["duplicate_sources_count"] = len(source_entries)
            matching_draft["manual_duplicate_sources_added"] = True
            seen_urls.add(source_url)
            continue

        # 公開済み記事と同一案件の手動候補は再掲載候補にしない。
        if any(same_store_news_candidate(candidate, row, prefecture=prefecture) for row in published_articles):
            continue

        published_date = parse_date(candidate.get("published_date", ""))
        if published_date:
            age_days = (now_jst().date() - published_date.date()).days
            if age_days > MAX_DRAFT_AGE_DAYS:
                continue
            candidate["age_days"] = age_days
            candidate["freshness"] = (
                "直近30日" if age_days <= RECENT_DAYS else "31〜90日前"
            )
        candidate["source_url"] = source_url
        candidate["status"] = "未確認・公開禁止"
        candidate.pop("approved_at", None)
        candidate.pop("published_at", None)
        drafts.append(candidate)
        seen_ids.add(candidate_id)
        seen_urls.add(source_url)
        added += 1
    return added

def load_manual_candidates():
    data = load_json(MANUAL_FILE)
    rows = data.get("candidates", [])
    return rows if isinstance(rows, list) else []


def main():
    prefecture = RUNTIME_PREFECTURE
    official_data, rss_data = load_json(OFFICIAL_FILE), load_json(RSS_FILE)
    official, official_excluded = collect_candidates_with_audit(official_data.get("candidates", []), "公式サイト", 1, prefecture=prefecture)
    rss, rss_excluded = collect_candidates_with_audit(rss_data.get("candidates", []), "RSS", 2, prefecture=prefecture)
    unique = merge_candidates(official + rss, prefecture=prefecture)
    published_data = load_json(PUBLISHED_FILE)
    published_articles = published_data.get("articles", []) if isinstance(published_data, dict) else []
    all_drafts = assign_unique_draft_ids(
        [make_draft(x, prefecture=prefecture) for x in unique],
        published_articles=published_articles,
    )
    excluded_rows = official_excluded + rss_excluded
    scoped_drafts = []
    for draft in all_drafts:
        if not is_in_store_scope(draft):
            excluded_rows.append(audit_excluded({
                "title": draft.get("title"), "url": draft.get("source_url"),
                "source_name": draft.get("source_name"), "published_date": draft.get("published_date"),
                "body_excerpt": draft.get("body_excerpt"),
            }, draft.get("collection_method", ""), draft.get("content_type", "サイト対象外") + "（サイト対象外）"))
        else:
            scoped_drafts.append(draft)
    old_count = sum(1 for x in scoped_drafts if x["freshness"] == "90日より前")
    for draft in scoped_drafts:
        if draft["freshness"] == "90日より前":
            excluded_rows.append(audit_excluded({
                "title": draft.get("title"), "url": draft.get("source_url"),
                "source_name": draft.get("source_name"), "published_date": draft.get("published_date"),
                "body_excerpt": draft.get("body_excerpt"),
            }, draft.get("collection_method", ""), "90日より前（通常候補から除外）"))
    # 古い記事も除外ログに残し、必要なら後から再確認できるようにする。
    drafts = [x for x in scoped_drafts if x["freshness"] != "90日より前"]
    manual_added = add_manual_candidates(drafts, load_manual_candidates(), published_articles, prefecture=prefecture)
    drafts.sort(key=sort_key)
    
    review_summary = annotate_review_flags(drafts)
    review_bucket_counts = {}
    review_bucket_detail_counts = {}
    for draft in drafts:
        bucket = draft.get("review_bucket", "確認待ち")
        review_bucket_counts[bucket] = review_bucket_counts.get(bucket, 0) + 1
        detail = draft.get("review_bucket_detail", "個別確認・保留")
        review_bucket_detail_counts[detail] = review_bucket_detail_counts.get(detail, 0) + 1

    freshness_counts, category_counts, municipality_counts, content_type_counts = {}, {}, {}, {}
    for draft in drafts:
        f = draft["freshness"]
        freshness_counts[f] = freshness_counts.get(f, 0) + 1
        for cat in draft["category"]:
            category_counts[cat] = category_counts.get(cat, 0) + 1
        content_type = draft.get("content_type", "その他施設・サービス（要確認）")
        content_type_counts[content_type] = content_type_counts.get(content_type, 0) + 1
        municipality = draft.get("municipality_group") or "地域要確認"
        municipality_counts[municipality] = municipality_counts.get(municipality, 0) + 1
    municipality_counts = dict(sorted(municipality_counts.items(), key=lambda item: (item[0] == "地域要確認", item[0])))
    excluded_counts = {}
    for row in excluded_rows:
        reason = row.get("exclusion_reason", "理由不明")
        excluded_counts[reason] = excluded_counts.get(reason, 0) + 1
    excluded_payload = {
        "generated_at": now_jst().isoformat(),
        "excluded_count": len(excluded_rows),
        "reason_counts": dict(sorted(excluded_counts.items())),
        "note": "除外候補は誤検出・取りこぼしの監査用です。公開・承認対象ではありません。理由は機械判定であり、必要に応じて元記事を再確認してください。",
        "candidates": excluded_rows[-500:],
    }
    with EXCLUDED_FILE.open("w", encoding="utf-8") as f:
        json.dump(excluded_payload, f, ensure_ascii=False, indent=2)
    output = {
        "generated_at": now_jst().isoformat(), "draft_count": len(drafts),
        "recent_draft_count": freshness_counts.get("直近30日", 0),
        "excluded_old_count": old_count, "excluded_scope_count": sum(1 for x in excluded_rows if "サイト対象外" in x.get("exclusion_reason", "")), "excluded_audit_count": len(excluded_rows), "excluded_reason_counts": excluded_payload["reason_counts"], "freshness_counts": freshness_counts,
        "category_counts": category_counts,
        "content_type_counts": dict(sorted(content_type_counts.items())),
        "municipality_counts": municipality_counts,
        "review_bucket_counts": review_bucket_counts,
        "review_bucket_detail_counts": dict(sorted(review_bucket_detail_counts.items())),
        **review_summary,
        "prefecture_id": prefecture["id"], "prefecture_name": prefecture["name"],
        "note": f"対象は{prefecture['name']}内の店舗・商業サービスの新店・開店、閉店、移転、リニューアルです。宿泊施設・観光レジャー・公共地域施設は対象外。90日より前の記事は通常候補から除外。日付不明は確認用に保持。すべて未確認・公開禁止です。",
        "drafts": drafts,
    }
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_FILE.open("w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print("公式サイト候補:", len(official), "RSS候補:", len(rss), "手動調査候補:", manual_added)
    print("統合後:", len(unique), "下書き候補:", len(drafts), "除外監査ログ:", len(excluded_rows), "理由別:", excluded_payload["reason_counts"], "90日より前の除外:", old_count)
    print("直近30日:", output["recent_draft_count"], "カテゴリー:", category_counts)
    print("鮮度:", freshness_counts, "保存先:", OUTPUT_FILE)
    print("施設タイプ別件数:", output["content_type_counts"])
    print("市町別件数:", municipality_counts)


if __name__ == "__main__":
    main()