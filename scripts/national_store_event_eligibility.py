"""Conservative eligibility gate for nationwide physical-store movement candidates.

This classifies discovery records only. It never grants publication permission.
"""
import re
import unicodedata


MOVEMENT_TERMS = (
    "新店", "新店舗", "新規開店", "新規出店", "オープン", "開店", "開業",
    "出店", "グランドオープン", "プレオープン", "営業開始", "開設",
    "閉店", "営業終了", "閉業", "店じまい", "移転", "リニューアル",
    "改装オープン", "営業再開",
)

# Physical retail / food / service premises. "店" suffix is handled separately
# so named branches such as "錦町店" can still be recognized as a store name.
STORE_CONTEXT_TERMS = (
    "店舗", "飲食店", "カフェ", "喫茶店", "レストラン", "食堂", "居酒屋",
    "ラーメン店", "書店", "薬局", "ドラッグストア", "スーパー", "コンビニ",
    "百貨店", "専門店", "美容室",
    "理容室", "サロン", "アパレル", "雑貨店", "家電量販店", "ホームセンター",
    "衣料品店", "パン店", "ベーカリー", "洋菓子店", "和菓子店",
)

NON_STORE_PATTERNS = (
    ("sports_or_competition", r"ゴルフ大会|大会が開幕|大会開催|選手権|リーグ戦|競技会|スポーツ大会|球場|競技場"),
    ("product_or_service_launch", r"新商品|新製品|商品発売|製品発売|商品発表|製品発表|新サービス|アプリリリース"),
    ("online_only_business", r"オンラインショップ|オンラインストア|ネットショップ|通販サイト|ECサイト|ウェブストア"),
    ("recruitment_or_construction", r"求人|採用情報|スタッフ募集|アルバイト募集|建設計画|整備計画|入札|出店計画|出店用地"),
    ("public_or_education_facility", r"オープンキャンパス|オープンラボ|図書館|市役所|県庁|学校|公民館|公共施設"),
)
TEMPORARY_SHOP_PATTERN = re.compile(
    r"ポップアップ|期間限定ショップ|期間限定店|期間限定ストア|催事出店|臨時出店|キッチンカー|屋台"
)
# Seasonal recreation and one-off event stories are not permanent store moves.
SEASONAL_RECREATION_PATTERN = re.compile(r"スキー場|ゲレンデ|リフト|スノーパーク")
TEMPORARY_EVENT_PATTERN = re.compile(
    r"クリスマスマーケット|マーケット開催|マルシェ|ビアフェス|キッチンカーフェス|"
    r"物産展|北海道展|フードフェス|フェス開催|祭り開催"
)
PERMANENT_SHOP_PATTERN = re.compile(r"常設店|常設店舗|本格出店|正式オープン")
STORE_SUFFIX_PATTERN = re.compile(r"[一-龥々ぁ-んァ-ヶーA-Za-z0-9・]{1,24}店")
MOVEMENT_PATTERN = re.compile("|".join(re.escape(term) for term in MOVEMENT_TERMS))


def _has_actual_movement(text):
    """Avoid treating a branch name ending in 岩出店 as the action 出店."""
    for match in MOVEMENT_PATTERN.finditer(text):
        term = match.group(0)
        if term != "出店":
            return True
        prefix = text[max(0, match.start() - 12):match.start()]
        suffix = text[match.end():match.end() + 12]
        # Valid constructions include 初/新規出店, location + に/へ出店,
        # and an explicit verb or plan after 出店. A bare kanji+出店 such as
        # 岩出店 is a branch-name occurrence, not an actual store action.
        if re.search(r"(?:新規|初|県内初|市内初|全国初|に|へ|で|から|として)$", prefix):
            return True
        if re.match(r"(?:する|します|した|し|予定|計画|決定|方針|を|が|へ|に|。|、|！|!)", suffix):
            return True
    return False


def _normalize(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or ""))).strip()


def classify_store_event_eligibility(candidate):
    """Return (status, reason); status is eligible, review_required, or excluded."""
    title = _normalize(candidate.get("title"))
    fields = (
        "description", "summary", "article_body_excerpt", "body_excerpt",
        "store_name", "facility_name",
    )
    extra = []
    for key in fields:
        value = candidate.get(key)
        if isinstance(value, (list, tuple)):
            value = " ".join(str(item) for item in value)
        if value:
            extra.append(_normalize(value))
    text = " ".join([title, *extra])
    has_movement = _has_actual_movement(text)
    context_text = MOVEMENT_PATTERN.sub(" ", text)
    context_compact = context_text.replace(" ", "")
    # Category labels are search metadata, not evidence that the article itself
    # describes a real store movement. In particular, a feed category such as
    # "新店・開店" must not turn an unrelated visit report into an opening.
    has_named_store_suffix = any(
        match.group(0) != "お店" and not match.group(0).startswith("お店")
        for match in STORE_SUFFIX_PATTERN.finditer(context_compact)
    )
    has_store_context = (
        any(term in context_text for term in STORE_CONTEXT_TERMS)
        or has_named_store_suffix
    )

    if SEASONAL_RECREATION_PATTERN.search(text):
        return "excluded", "seasonal_recreation_facility"

    if TEMPORARY_EVENT_PATTERN.search(text):
        # A genuine shop move embedded in an event story is kept for human review.
        if has_store_context and has_movement:
            return "review_required", "store_movement_embedded_in_temporary_event"
        return "excluded", "temporary_market_or_festival"

    if TEMPORARY_SHOP_PATTERN.search(text) and not PERMANENT_SHOP_PATTERN.search(text):
        return "excluded", "temporary_or_pop_up_shop"

    for reason, pattern in NON_STORE_PATTERNS:
        if re.search(pattern, text) and not (has_store_context and has_movement):
            return "excluded", reason

    if not has_movement:
        return "excluded", "no_actual_store_movement"

    if has_store_context:
        return "eligible", "physical_store_and_movement_evidence"

    # Keep ambiguous commercial-facility stories for a human check rather than
    # silently discarding a tenant opening whose snippet lacks store wording.
    if re.search(r"商業施設|ショッピングモール|駅ビル|複合施設|テナント", text):
        return "review_required", "commercial_facility_context_needs_review"

    return "review_required", "store_context_not_confirmed"


def annotate_store_event_eligibility(candidate):
    status, reason = classify_store_event_eligibility(candidate)
    result = dict(candidate)
    result["store_event_eligibility"] = status
    result["store_event_eligibility_reason"] = reason
    return result
