"""Shared, conservative appraisal for prefecture-specific store-news candidates.

This module reuses the production Yamaguchi collector's content rules while
resolving geographic scope from the selected prefecture configuration.
"""
import re
import sys
from datetime import date

ROOT = __import__("pathlib").Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import generate_drafts as collector
from prefecture_config import load_config


def _other_prefecture_in_location(title, body, target_name, outside_aliases=None):
    prefectures = [
        "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県",
        "茨城県", "栃木県", "群馬県", "埼玉県", "千葉県", "東京都", "神奈川県",
        "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
        "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県",
        "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県", "広島県",
        "山口県", "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県",
        "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県",
    ]
    title_text = collector.clean_text(title)
    body_text = collector.clean_text(body)
    # These place-name aliases are used only as hard exclusions when they
    # appear in the candidate headline. They cover common destination names
    # that omit the prefecture/city suffix in retailer headlines.
    outside_title_aliases = outside_aliases or {}
    for alias, prefecture_name in outside_title_aliases.items():
        if prefecture_name != target_name and alias in title_text:
            return prefecture_name

    # An explicitly stated non-target prefecture + municipality anywhere in
    # the article body is a location signal, not a generic regional mention.
    # Search the full extracted body: official releases often put the address
    # after introductory boilerplate rather than in the first 180 characters.
    for name in prefectures:
        if name != target_name and (
            name in title_text or
            re.search(re.escape(name) + r".{0,20}?(?:市|区|町|村)", body_text)
        ):
            return name
    return ""


def _municipality(title, body, prefecture, source):
    towns = prefecture.get("municipalities", [])
    title_text = collector.clean_text(title)
    body_text = collector.clean_text(body)
    found = [town for town in towns if town in title_text]
    if len(found) == 1:
        return found[0], "見出しで確認"
    if len(found) > 1:
        return "", "見出しに複数市町"
    # Resolve trusted first-party facility aliases before scanning addresses.
    # Corporate articles may contain both the operator HQ and the actual store.
    aliases = source.get("location_aliases", {})
    alias_matches = list(dict.fromkeys(
        municipality for alias, municipality in aliases.items()
        if alias in title_text or alias in body_text
    ))
    if len(alias_matches) == 1 and alias_matches[0] in towns:
        return alias_matches[0], "公式記事内の施設名・所在地対応で確認"
    if len(alias_matches) > 1:
        return "", "本文に複数の施設所在地候補"
    # An explicit prefecture + municipality address is stronger than a bare
    # municipality mention in body text, which may be comparative context.
    explicit = [
        town for town in towns
        if re.search(re.escape(prefecture["name"]) + r"\s*" + re.escape(town), body_text)
    ]
    if len(set(explicit)) == 1:
        return explicit[0], "本文の住所で確認"
    if len(set(explicit)) > 1:
        return "", "本文に複数の住所候補"
    body_found = [town for town in towns if town in body_text]
    if len(body_found) == 1:
        return body_found[0], "本文で確認（住所形式ではない）"
    default = str(source.get("default_municipality") or "").strip()
    if default in towns and source.get("type") == "commercial_facility_shop_news":
        return default, "施設公式情報源の所在地設定"
    return "", "市町村未確認"


def appraise_candidate(candidate, prefecture_id, source=None, today=None):
    """Return a non-publishing appraisal record; missing evidence always means hold."""
    config = load_config()
    prefecture = config["prefectures"].get(prefecture_id)
    if not prefecture:
        raise ValueError(f"unknown prefecture: {prefecture_id}")
    source = source or {}
    title = collector.clean_text(candidate.get("title"))
    body = collector.clean_text(candidate.get("body_excerpt") or candidate.get("description") or "")
    result = {
        "decision": "保留",
        "category": "",
        "content_type": "",
        "municipality": "",
        "municipality_basis": "",
        "published_date": collector.clean_text(candidate.get("published_date")),
        "event_date": "",
        "reasons": [],
    }
    if not title:
        result["decision"] = "除外"
        result["reasons"].append("タイトル不足")
        return result
    if collector.is_listing_candidate(title, candidate.get("url", ""), candidate.get("source_url", "")):
        result["decision"] = "除外"
        result["reasons"].append("一覧・カテゴリーページ")
        return result
    outside = _other_prefecture_in_location(
        title, body, prefecture["name"], prefecture.get("outside_location_aliases", {})
    )
    if outside:
        result["decision"] = "除外"
        result["reasons"].append(f"{outside}の情報と確認")
        return result
    if collector.is_event_only_content(title, body):
        result["decision"] = "除外"
        result["content_type"] = "イベント・催事"
        result["reasons"].append("イベント・催事")
        return result

    # A shopping-centre-wide renewal is not an individual shop update.
    # Corporate release headlines often use the facility name plus
    # "リニューアルオープン", which otherwise looks like a store opening.
    facility_aliases = source.get("location_aliases", {})
    facility_wide_renewal = False
    if source.get("type") == "corporate_news" and re.search(
        r"(?:リニューアル|全面改装|大規模改装|全館改装)", title
    ):
        for alias in facility_aliases:
            if not alias or alias not in title:
                continue
            prefix = title.split(alias, 1)[0]
            # Permit a date and decorative brackets before the facility name,
            # but do not treat "Cafe X が [facility] にリニューアル" as
            # a whole-facility renewal.
            prefix = re.sub(
                r"^\\s*(?:令和\\d+年\\d+月\\d+日|\\d{1,2}月\\d{1,2}日)?"
                r"(?:\\s*[（(][^）)]*[）)])?\\s*",
                "",
                prefix,
            )
            prefix = re.sub(r"[\\s「」『』【】『』:：・,，。.!！?？\\-‐―]", "", prefix)
            if not prefix:
                facility_wide_renewal = True
                break
    if facility_wide_renewal:
        result["decision"] = "除外"
        result["content_type"] = "商業施設全体の改装"
        result["reasons"].append(
            "商業施設全体のリニューアル告知（個別店舗の開店・閉店・移転・改装ではない）"
        )
        return result
    # A headline may say "NEW OPEN" even when the article is only about
    # a temporary pop-up/event booth. These are not permanent store changes.
    temporary_event_patterns = (
        r"ポップアップ(?:ストア|ショップ)?",
        r"POP\s*UP",
        r"期間限定.{0,25}(?:出店|出展|催事|イベント)",
        r"(?:イベント|マルシェ|フェス|祭り|催事).{0,25}(?:出店|出展)",
        r"(?:出店|出展).{0,25}(?:イベント|マルシェ|フェス|祭り|催事)",
    )
    if any(re.search(pattern, body, flags=re.IGNORECASE) for pattern in temporary_event_patterns):
        result["decision"] = "除外"
        result["content_type"] = "イベント・催事"
        result["reasons"].append("期間限定ポップアップ・催事出店（常設店舗の変更ではない）")
        return result
    in_store_brand_terms = (
        "取り扱い開始", "取扱い開始", "取扱開始", "店内で",
        "既存ショップ内", "ショップ内で", "店内にて",
        "ブランドコーナー", "コーナーを設置", "ブランド導入",
        "取り扱い中のショップ", "取扱中のショップ",
    )
    standalone_store_terms = (
        "独立店舗", "新店舗として", "新店舗を開店", "新店舗が開店",
        "新店として", "新規出店", "店舗を新設", "新店をオープン",
        "新店舗をオープン",
    )
    standalone_store_evidence = any(
        term in title + " " + body for term in standalone_store_terms
    )
    if any(term in body for term in in_store_brand_terms) and not standalone_store_evidence:
        result["decision"] = "除外"
        result["content_type"] = collector.classify_content_type(title, body)
        result["reasons"].append(
            "既存店舗内のブランド追加・商品取扱開始（独立した店舗の開店ではない）"
        )
        return result

    # Product, menu and promotional announcements are not store-change news.
    promotion_only_terms = (
        "新商品", "新メニュー", "季節限定メニュー", "限定メニュー",
        "メニュー登場", "メニューを開始", "商品発売", "販売開始",
        "販売スタート", "取り扱い開始", "取扱い開始", "取扱開始",
        "キャンペーン", "セール", "割引", "クーポン", "ポイント還元",
        "フェア開催", "予約受付開始",
    )
    explicit_store_opening = bool(re.search(
        r"(?:新店舗|新店|独立店舗|店舗)を?(?:新規)?(?:オープン|開店|開業)|"
        r"(?:新店舗|新店|独立店舗)として.{0,30}(?:オープン|開店|開業)|"
        r"(?:新店舗|新店|独立店舗).{0,20}(?:オープン|開店|開業)",
        title + " " + body,
    ))
    if any(term in title + " " + body for term in promotion_only_terms) and not explicit_store_opening:
        result["decision"] = "除外"
        result["content_type"] = "商品・メニュー・販促告知"
        result["reasons"].append(
            "商品・メニュー・割引・キャンペーン等の告知（店舗の開店・閉店・移転・改装ではない）"
        )
        return result
    if not collector.is_store_news(title, body):
        result["decision"] = "除外"
        result["reasons"].append("店舗の開店・閉店・移転・改装を示す根拠なし")
        return result
    content_type = collector.classify_content_type(title, body)
    result["content_type"] = content_type
    if content_type in {"宿泊施設", "観光・レジャー", "公共・地域施設", "イベント・催事"}:
        result["decision"] = "除外"
        result["reasons"].append(f"{content_type}（サイト対象外）")
        return result
    categories = list(dict.fromkeys(
        collector.detect_categories(title) + collector.detect_categories(body)
    ))
    if not categories:
        result["reasons"].append("店舗動作の種類を特定できない")
    else:
        result["category"] = categories[0]
    municipality, basis = _municipality(title, body, prefecture, source)
    result["municipality"] = municipality
    result["municipality_basis"] = basis
    if not municipality:
        result["reasons"].append("県内の市町村・所在地を確認できない")
    if len(body) < 40:
        result["reasons"].append("記事本文の根拠が不足")
    published = collector.parse_date(result["published_date"])
    if not published:
        result["reasons"].append("記事公開日を確認できない")
    else:
        reference = today or date.today()
        age = (reference - published.date()).days
        if age < 0:
            result["reasons"].append("記事公開日が未来日")
        elif age > 90:
            result["decision"] = "除外"
            result["reasons"].append("記事公開日が90日より前")
        elif age > 30:
            result["reasons"].append("記事公開日が31〜90日前・鮮度確認")
    event_date = collector.extract_event_date(title, body, result["published_date"])
    result["event_date"] = event_date
    if not event_date:
        result["reasons"].append("店舗動作日を本文から特定できない")
    else:
        date_flags = collector.event_date_review_flags(
            title, body, event_date, result["published_date"],
            reference_date=today or date.today(),
        )
        result["reasons"].extend(date_flags)
    if not body:
        result["reasons"].append("記事本文を取得できない")
    if result["decision"] != "除外":
        result["decision"] = "査定通過・人手確認必須" if not result["reasons"] else "保留"
    return result
