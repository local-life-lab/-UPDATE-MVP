"""Six-item publication gate shared by every prefecture.

Discovery remains review-only. This module only labels a candidate as
``auto_publish_ready`` when an official primary source supports all six
required items: store name, municipality, source publication date, store
event date, current/planned business status, and source URL. Everything else
is routed to human approval or held. It never publishes by itself.
"""
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

JST = timezone(timedelta(hours=9))

OFFICIAL_AUTHORITIES = {
    "operator_first_party",
    "facility_first_party",
    "corporate_first_party",
    "store_first_party",
    "official_social",
    "government_first_party",
    "municipal_government_first_party",
    "official_press_release",
}

# Domains already verified in the Yamaguchi pipeline, plus PR TIMES as a
# company-issued press-release channel. A domain alone is never enough: the
# six-item checks below must also pass on the article evidence.
OFFICIAL_DOMAINS = {
    "aeontown.co.jp", "hoshiplaza.co.jp", "seamall.jp", "sunpark.co.jp",
    "tokuyamadeck.com", "yayoiken.com", "koshidakaholdings.co.jp",
    "mrk09.co.jp", "watts-jp.com", "ps-glow.com", "ys-holdings.co.jp",
    "trial-net.co.jp", "shimamura.gr.jp", "s-birthday.com",
    "saizeriya.co.jp", "loft.co.jp", "24028.jp", "izumi.jp",
    "izumi.co.jp", "wjrsd.co.jp", "shamine.jp", "prtimes.jp",
}

INDUSTRY_KEYWORDS = (
    ("カフェ", ("カフェ", "喫茶店", "コーヒー店", "珈琲店")),
    ("飲食店", ("飲食店", "レストラン", "食堂", "居酒屋", "ラーメン", "寿司",
                "焼肉", "パン店", "ベーカリー", "洋菓子", "和菓子", "弁当")),
    ("美容", ("美容室", "理容室", "サロン", "ネイル", "エステ")),
    ("小売", ("スーパー", "ドラッグストア", "コンビニ", "書店", "雑貨店",
              "アパレル", "衣料品", "家電量販店", "ホームセンター", "百貨店",
              "専門店", "薬局")),
    ("サービス", ("クリニック", "整骨院", "接骨院", "学習塾", "フィットネス",
                  "ジム", "レンタカー", "クリーニング")),
)

MOVEMENT_STATUS = (
    ("閉店", ("閉店", "営業終了", "閉業", "店じまい")),
    ("移転", ("移転",)),
    ("リニューアル", ("リニューアル", "改装オープン", "営業再開")),
    ("開店", ("新規開店", "新規出店", "グランドオープン", "プレオープン",
              "オープン", "開店", "開業", "出店", "営業開始")),
)

AMBIGUOUS_DATE = re.compile(
    r"\d{1,2}月(?:初旬|上旬|中旬|下旬|末)|近日|まもなく|今春|今夏|今秋|今冬|来春|来夏|来秋|来冬"
)


def clean(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or ""))).strip()


def evidence_text(candidate):
    parts = [clean(candidate.get("title"))]
    for key in ("article_body_excerpt", "body_excerpt", "description", "summary",
                "identity_evidence_text", "location_context",
                "store_address", "address", "facility_address"):
        value = candidate.get(key)
        if isinstance(value, (list, tuple)):
            value = " ".join(str(item) for item in value)
        if clean(value):
            parts.append(clean(value))
    return " ".join(parts)


def parse_iso_date(value):
    text = clean(value)[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def host_of(url):
    try:
        parsed = urlsplit(clean(url))
    except ValueError:
        return "", ""
    return parsed.scheme.lower(), (parsed.hostname or "").lower().rstrip(".")


def classify_industry(candidate):
    explicit = clean(candidate.get("industry"))
    if explicit:
        for label, _ in INDUSTRY_KEYWORDS:
            if label in explicit:
                return label
        return explicit
    text = evidence_text(candidate)
    for label, keywords in INDUSTRY_KEYWORDS:
        if any(keyword in text for keyword in keywords):
            return label
    return "その他店舗"


def official_source(candidate):
    """Return (is_official, basis). Secondary media never counts as official."""
    url = clean(candidate.get("article_url") or candidate.get("url")
                or candidate.get("source_url"))
    scheme, host = host_of(url)
    if scheme != "https" or not host or host in {"news.google.com", "www.news.google.com"}:
        return False, "source_url_not_resolved_https"
    authority = clean(candidate.get("source_authority") or candidate.get("authority"))
    if authority in OFFICIAL_AUTHORITIES:
        return True, f"authority:{authority}"
    if candidate.get("official_source_verified") is True:
        return True, "official_source_verified"
    reliability = candidate.get("source_reliability_details") or []
    if isinstance(reliability, list) and any(
        isinstance(row, dict) and row.get("rank") == 3
        and clean(row.get("source_url")) == url
        for row in reliability
    ):
        return True, "verified_official_domain_record"
    if host.endswith(".lg.jp") or host.endswith(".go.jp"):
        return True, "government_domain"
    if any(host == domain or host.endswith("." + domain) for domain in OFFICIAL_DOMAINS):
        return True, f"official_domain:{host}"
    return False, "official_source_not_verified"


URL_PATTERN = re.compile(r"https://[^\s<>\"')\]]+")
SOCIAL_HOSTS = {
    "instagram.com": "公式SNS候補（Instagram）",
    "x.com": "公式SNS候補（X）",
    "twitter.com": "公式SNS候補（X）",
    "facebook.com": "公式SNS候補（Facebook）",
    "line.me": "公式SNS候補（LINE）",
}
EXCLUDED_LINK_HOSTS = {
    "news.google.com", "www.google.com", "google.com", "goo.gl",
    "bit.ly", "t.co", "youtube.com", "www.youtube.com", "youtu.be",
}


def extract_official_link_candidates(candidate, text):
    """Find likely official links mentioned by a secondary source.

    Regional-media articles often link the store's official site or SNS.
    Those links are only candidates for a human to verify; finding one
    never makes the candidate official by itself.
    """
    source_url = clean(candidate.get("article_url") or candidate.get("url")
                       or candidate.get("source_url"))
    _, source_host = host_of(source_url)
    fields = [text]
    for key in ("official_url", "store_url", "website", "links", "urls"):
        value = candidate.get(key)
        if isinstance(value, (list, tuple)):
            fields.extend(str(item) for item in value)
        elif value:
            fields.append(str(value))
    seen, rows = set(), []
    for raw in URL_PATTERN.findall(" ".join(fields)):
        url = raw.rstrip(".,、。)")
        scheme, host = host_of(url)
        if scheme != "https" or not host or url in seen:
            continue
        seen.add(url)
        if host == source_host or host in EXCLUDED_LINK_HOSTS:
            continue
        bare = host[4:] if host.startswith("www.") else host
        if bare in SOCIAL_HOSTS:
            kind, rank = SOCIAL_HOSTS[bare], 1
        elif host.endswith(".lg.jp") or host.endswith(".go.jp"):
            kind, rank = "行政公式候補", 0
        elif bare == "prtimes.jp":
            kind, rank = "企業発表候補（PR TIMES）", 0
        elif any(bare == d or bare.endswith("." + d) for d in OFFICIAL_DOMAINS):
            kind, rank = "検証済み公式ドメイン候補", 0
        else:
            kind, rank = "店舗・企業公式サイト候補", 2
        rows.append({"url": url, "host": host, "kind": kind, "rank": rank})
    rows.sort(key=lambda row: (row["rank"], row["url"]))
    return [{k: row[k] for k in ("url", "host", "kind")} for row in rows[:5]]


def extract_store_name(candidate, text):
    explicit = clean(candidate.get("store_name"))
    if explicit and explicit in text:
        return explicit
    title = clean(candidate.get("title"))
    quoted = list(dict.fromkeys(re.findall(r"[「『]([^」』]{2,40})[」』]", title)))
    # A quoted title name counts only when the body repeats it, so a quoted
    # campaign or facility name in a headline cannot become the store name.
    body = text[len(title):]
    confirmed = [name for name in quoted if name in body]
    if len(confirmed) == 1:
        return confirmed[0]
    body_quoted = list(dict.fromkeys(
        re.findall(r"[「『]([^」』]{2,40})[」』]", body)))
    movement = ("オープン", "開店", "閉店", "移転", "リニューアル", "営業")
    named = [name for name in body_quoted
             if any(term in body[max(0, body.find(name) - 20):body.find(name) + len(name) + 30]
                    for term in movement)]
    return named[0] if len(named) == 1 else ""


def extract_municipality(candidate, text, municipality_names):
    prefecture_name = clean(candidate.get("prefecture_name"))
    explicit = clean(candidate.get("municipality"))
    names = [clean(name) for name in (municipality_names or []) if clean(name)]
    if explicit and explicit in names and explicit in text:
        return explicit
    matches = [name for name in names if name in text]
    # Longest names first so 松江市 wins over a shorter overlapping match.
    matches.sort(key=len, reverse=True)
    unique = [name for name in dict.fromkeys(matches)
              if not any(name != other and name in other for other in matches)]
    return unique[0] if len(unique) == 1 else ""


def extract_event_date(candidate, text, published_date):
    for key in ("event_date", "opening_date", "closing_date", "store_event_date"):
        value = parse_iso_date(candidate.get(key))
        if value:
            return value, "explicit_field"
    if AMBIGUOUS_DATE.search(text):
        return None, "ambiguous_event_date_text"
    movement = re.compile("|".join(
        re.escape(term) for _, terms in MOVEMENT_STATUS for term in terms
    ))
    found = set()
    for sentence in re.split(r"(?<=[。！？!?])", text):
        if not movement.search(sentence):
            continue
        for match in re.finditer(
                r"(20\d{2})年(\d{1,2})月(\d{1,2})日"
                r"|(20\d{2})[/.](\d{1,2})[/.](\d{1,2})", sentence):
            groups = [g for g in match.groups() if g]
            match = type("M", (), {"group": lambda self, i, g=groups: g[i - 1]})()
            try:
                found.add(date(int(match.group(1)), int(match.group(2)), int(match.group(3))))
            except ValueError:
                pass
        if not found:
            for match in re.finditer(r"(?<!\d)(\d{1,2})月(\d{1,2})日", sentence):
                if not published_date:
                    continue
                try:
                    value = date(published_date.year, int(match.group(1)), int(match.group(2)))
                except ValueError:
                    continue
                if abs((value - published_date).days) <= 120:
                    found.add(value)
    if len(found) == 1:
        return next(iter(found)), "movement_sentence"
    return None, "event_date_missing_or_ambiguous"


def business_status(candidate, text, event_date, today):
    explicit = clean(candidate.get("business_status") or candidate.get("operating_status"))
    if explicit:
        return explicit
    categories = candidate.get("categories") or candidate.get("category") or []
    if isinstance(categories, str):
        categories = [categories]
    category_text = " ".join(clean(item) for item in categories)
    matched = []
    for label, terms in MOVEMENT_STATUS:
        if label in category_text or any(term in text for term in terms):
            matched.append(label)
    # Opening + closing in one record is a conflict a human must resolve.
    if "開店" in matched and "閉店" in matched:
        return ""
    if len(matched) != 1:
        return ""
    label = matched[0]
    if not event_date:
        # The movement itself is confirmed even when its date is not; the
        # event-date item stays missing on its own.
        return {"開店": "開店", "閉店": "閉店", "移転": "移転",
                "リニューアル": "リニューアル"}[label]
    if label == "開店":
        return "開店予定" if event_date > today else "開店済み"
    if label == "閉店":
        return "閉店予定" if event_date > today else "閉店済み"
    if label == "移転":
        return "移転予定" if event_date > today else "移転済み"
    return "リニューアル予定" if event_date > today else "リニューアル済み"


def evaluate_publication_gate(candidate, municipality_names=None, today=None):
    """Evaluate the shared six-item gate without granting publication."""
    today = today or datetime.now(JST).date()
    text = evidence_text(candidate)
    published = parse_iso_date(candidate.get("published_date"))
    event, event_basis = extract_event_date(candidate, text, published)
    store_name = extract_store_name(candidate, text)
    municipality = extract_municipality(candidate, text, municipality_names)
    status = business_status(candidate, text, event, today)
    source_url = clean(candidate.get("article_url") or candidate.get("url")
                       or candidate.get("source_url"))
    is_official, official_basis = official_source(candidate)

    checks = {
        "store_name": bool(store_name),
        "municipality": bool(municipality),
        "published_date": bool(published and published <= today + timedelta(days=1)),
        "event_date": bool(event),
        "business_status": bool(status),
        "source_url": bool(source_url and host_of(source_url)[0] == "https"
                           and host_of(source_url)[1] not in
                           {"news.google.com", "www.news.google.com"}),
    }
    missing = [key for key, ok in checks.items() if not ok]
    reasons = [f"missing_{key}" for key in missing]
    # Policy (2027-01-02): a store that has already opened may auto-publish
    # on reliable secondary reporting when every other item is confirmed.
    # Future openings, closures, relocations and renovations still require
    # official corroboration.
    already_open = bool(event and event <= today
                        and clean(status).startswith(("開店", "営業中")))
    if not is_official and not already_open:
        reasons.append(official_basis)
    if clean(candidate.get("store_event_eligibility")) == "excluded":
        reasons.append("store_event_excluded")
    elif clean(candidate.get("store_event_eligibility")) not in ("", "eligible"):
        reasons.append("store_event_needs_review")
    if clean(candidate.get("routing_confidence")) != "high":
        reasons.append("routing_confidence_not_high")
    if candidate.get("manual_hold") is True:
        reasons.append("manual_hold")
    if candidate.get("review_flags"):
        reasons.append("review_flags_present")
    if candidate.get("duplicate_review") or candidate.get("duplicate_candidate_ids"):
        reasons.append("duplicate_review_required")

    if not clean(candidate.get("prefecture_id")) or \
            clean(candidate.get("store_event_eligibility")) == "excluded":
        decision = "hold"
    elif not reasons:
        decision = "auto_publish_ready"
    else:
        decision = "needs_approval"

    return {
        "publication_decision": decision,
        "auto_publish_ready": decision == "auto_publish_ready",
        "six_item_checks": checks,
        "six_item_values": {
            "store_name": store_name,
            "municipality": municipality,
            "published_date": published.isoformat() if published else "",
            "event_date": event.isoformat() if event else "",
            "business_status": status,
            "source_url": source_url,
        },
        "official_source": is_official,
        "already_open_secondary": bool(already_open and not is_official),
        "official_source_basis": official_basis,
        "official_link_candidates": extract_official_link_candidates(candidate, text),
        "event_date_basis": event_basis,
        "industry": classify_industry(candidate),
        "publication_gate_reasons": reasons,
    }


def annotate_publication_gate(candidate, municipality_names=None, today=None):
    result = dict(candidate)
    result.update(evaluate_publication_gate(result, municipality_names, today))
    # Discovery output stays review-only until the publication pipeline,
    # running under a prefecture activation gate, consumes ready records.
    result["publication_allowed"] = False
    return result


def _corroboration_key(row):
    values = row.get("six_item_values") or {}
    parts = [
        clean(row.get("prefecture_id")), clean(values.get("store_name")),
        clean(values.get("municipality")), clean(values.get("event_date")),
        clean(values.get("business_status"))[:2],
    ]
    return tuple(parts) if all(parts) else None


def annotate_corroboration(rows):
    """Mark secondary reports already covered by an official ready record.

    The same opening is often reported by both a company press release and
    regional media. The media copy needs no separate human review once the
    official record passed all six items, so it is flagged and kept out of
    the review queue. Its decision itself does not change.
    """
    ready = {}
    for row in rows:
        key = _corroboration_key(row)
        if key and row.get("publication_decision") == "auto_publish_ready":
            ready.setdefault(key, row)
    result = []
    for row in rows:
        row = dict(row)
        key = _corroboration_key(row)
        official = ready.get(key) if key else None
        if official is not None and row.get("publication_decision") != "auto_publish_ready":
            values = official.get("six_item_values") or {}
            row["corroborated_by_official_url"] = values.get("source_url", "")
            row["corroborated_duplicate"] = True
        result.append(row)
    return result
