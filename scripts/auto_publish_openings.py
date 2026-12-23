#!/usr/bin/env python3
"""Publish only new openings that meet an explicit, fail-closed source and data policy."""
import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from prefecture_runtime import get_data_file, get_publication_prefecture
from article_scope import normalize_article_prefecture

PREFECTURE = get_publication_prefecture()
DATA = get_data_file("published.json", PREFECTURE).parent
CONFIG_PATH = ROOT / "data" / "prefecture_config.json"
def enforce_publication_scope():
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    default_id = config.get("default_prefecture")
    prefecture_id = __import__("os").environ.get("PREFECTURE_ID", default_id).strip()
    prefecture = config.get("prefectures", {}).get(prefecture_id)
    if not prefecture or not prefecture.get("enabled") or not prefecture.get("collection_enabled"):
        raise SystemExit(f"Publication blocked: inactive prefecture {prefecture_id}")
    if not prefecture.get("publication_enabled", False):
        raise SystemExit(f"Publication blocked: {prefecture_id} publication is disabled")
JST = timezone(timedelta(hours=9))
LEGACY_YAMAGUCHI_MUNICIPALITIES = {
    "下関市", "宇部市", "山口市", "萩市", "防府市", "下松市", "岩国市",
    "光市", "長門市", "柳井市", "美祢市", "周南市", "山陽小野田市",
    "周防大島町", "和木町", "上関町", "田布施町", "平生町", "阿武町",
}
PREFECTURE_CONFIG_FILE = ROOT / "data" / "prefecture_config.json"

def read_json(name, default):
    path = DATA / name
    if not path.exists():
        return default
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{name}: JSON root must be an object")
    return value

def load_prefecture_settings():
    config = json.loads(PREFECTURE_CONFIG_FILE.read_text(encoding="utf-8"))
    prefectures = config.get("prefectures")
    default_id = str(config.get("default_prefecture") or "").strip()
    if not isinstance(prefectures, dict) or default_id not in prefectures:
        raise ValueError("都道府県設定が不正です")
    return default_id, prefectures


def prefecture_policy(prefecture_id, prefectures, legacy_policy):
    prefecture = prefectures.get(prefecture_id)
    if not isinstance(prefecture, dict):
        raise ValueError(f"未設定の都道府県です: {prefecture_id}")
    policy = prefecture.get("auto_opening")
    if policy is None and prefecture_id == "yamaguchi":
        # Backward compatibility: retain the currently deployed Yamaguchi allowlist.
        policy = {"enabled": True, "allowed_domains": legacy_policy.get("allowed_domains", [])}
    if not isinstance(policy, dict):
        policy = {"enabled": False, "allowed_domains": []}
    return prefecture, policy


def candidate_prefecture_id(draft, default_id):
    # Existing review data predates prefecture tagging and is treated as the
    # configured default prefecture only. It is never silently reassigned elsewhere.
    return str(draft.get("prefecture_id") or default_id).strip()

def parse_date(value):
    try:
        return date.fromisoformat(str(value or "").strip()[:10])
    except (TypeError, ValueError):
        return None

def host_of(url):
    try:
        parsed = urlsplit(str(url or "").strip())
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme != "https" or not host or parsed.username or parsed.password:
            return ""
        return host
    except ValueError:
        return ""

def allowed_host(url, domains):
    host = host_of(url)
    return bool(host and any(host == d or host.endswith("." + d) for d in domains))

def has_exact_user_verified_instagram_exception(draft, today=None):
    """Allow one explicitly user-confirmed store/reel without broad Instagram domain trust."""
    exception = draft.get("manual_publication_exception")
    if not isinstance(exception, dict):
        return False
    reel_url = "https://www.instagram.com/reel/DhPoYIvNQsr/"
    account_url = "https://www.instagram.com/mihori_pre_aoi/"
    verified = parse_date(exception.get("verified_at"))
    today = today or datetime.now(JST).date()
    if not verified or (today - verified).days < 0 or (today - verified).days > 3:
        return False
    if (
        str(draft.get("id") or "") != "c8d41f6a92b7305e"
        or exception.get("type") != "user_confirmed_official_instagram_opening"
        or exception.get("candidate_id") != "c8d41f6a92b7305e"
        or exception.get("source_url") != reel_url
        or exception.get("account_url") != account_url
        or draft.get("source_url") != reel_url
        or draft.get("source_record_type") != "manual_verified_official_social"
        or draft.get("source_checked_at") != exception.get("verified_at")
        or draft.get("event_date") != "2026-12-21"
        or draft.get("store_name") != "唐揚げ専門店みほり峠 プリムールあおい店"
        or draft.get("address") != "山口県山口市葵1-4-70"
    ):
        return False
    sources = draft.get("source_urls")
    if not isinstance(sources, list) or not any(
        isinstance(source, dict) and source.get("url") == reel_url for source in sources
    ):
        return False
    checks = draft.get("source_link_checks")
    if not isinstance(checks, list) or not any(
        isinstance(check, dict)
        and check.get("url") == reel_url
        and check.get("final_url") == reel_url
        and check.get("status") == "manual_verified"
        for check in checks
    ):
        return False
    return True


def eligible_reasons(draft, config, today=None, prefecture=None):
    """Return reasons for holding a candidate; empty means every gate passed."""
    today = today or datetime.now(JST).date()
    reasons = []
    user_verified_social_exception = has_exact_user_verified_instagram_exception(draft, today=today)
    prefecture = prefecture or {
        "id": "yamaguchi", "name": "山口県",
        "municipalities": sorted(LEGACY_YAMAGUCHI_MUNICIPALITIES),
    }
    municipalities = set(prefecture.get("municipalities") or [])
    prefecture_name = str(prefecture.get("name") or "").strip()
    if not municipalities or not prefecture_name:
        reasons.append("都道府県の市町村設定が不足")
    categories = draft.get("category", [])
    if isinstance(categories, str):
        categories = [categories]
    if categories != ["新店・開店"]:
        reasons.append("新店・開店だけの候補ではない")
    if draft.get("content_type") != "店舗・商業施設":
        reasons.append("店舗・商業施設として確定していない")
    if draft.get("status") != "未確認・公開禁止":
        reasons.append("候補の公開禁止ステータスが不正")
    if draft.get("manual_hold") is True and not user_verified_social_exception:
        reasons.append("手動保留フラグあり")
    if draft.get("review_flags") and not user_verified_social_exception:
        reasons.append("確認フラグあり")
    if draft.get("duplicate_review") or draft.get("duplicate_candidate_ids"):
        reasons.append("重複確認が必要")
    if draft.get("freshness") != "直近30日" and not user_verified_social_exception:
        reasons.append("記事の鮮度が直近30日ではない")
    store_name = str(draft.get("store_name") or "").strip()
    address = str(draft.get("address") or "").strip()
    name_candidates = draft.get("store_name_candidates")
    if (
        draft.get("store_name_extraction_status") != "単一候補"
        or not isinstance(name_candidates, list)
        or len(name_candidates) != 1
        or str(name_candidates[0]).strip() != store_name
    ):
        reasons.append("店舗名が本文から一意に抽出できていない")
    address_candidates = draft.get("address_candidates")
    if (
        draft.get("address_extraction_status") != "住所形式を抽出"
        or not isinstance(address_candidates, list)
        or len(address_candidates) != 1
        or str(address_candidates[0]).strip() != address
    ):
        reasons.append("住所が本文から一意に抽出できていない")
    if draft.get("opening_status_evidence") not in ("実施済み表現あり", "予定表現あり"):
        reasons.append("開店の実施・予定を示す明確な表現がない")
    if len(store_name) < 2:
        reasons.append("店舗名の明示データがない")
    # The extracted identity must still be present in the original title/body
    # evidence. This prevents stale or manually altered structured fields from
    # passing the publication gate without matching source text.
    identity_evidence = unicodedata.normalize(
        "NFKC", str(draft.get("identity_evidence_text") or "")
    )
    normalized_store_name = unicodedata.normalize("NFKC", store_name)
    normalized_address = unicodedata.normalize("NFKC", address)
    if not identity_evidence:
        reasons.append("店舗名・住所の原文照合データがない")
    else:
        if not normalized_store_name or normalized_store_name not in identity_evidence:
            reasons.append("店舗名がタイトル・本文の原文と一致しない")
        if normalized_address and normalized_address not in identity_evidence:
            reasons.append("住所が本文・公式所在地の原文と一致しない")
    if len(address) < 8 or not any(x in address for x in municipalities):
        reasons.append(f"{prefecture_name}内の市町名を含む住所の明示データがない")
    municipality = str(draft.get("municipality") or "").strip()
    if municipality not in municipalities:
        reasons.append("所在地の市町が確定していない")
    if address and municipality and not address.startswith(prefecture_name + municipality):
        reasons.append("住所と市町名が一致していない")
    if not draft.get("opening_action_evidence"):
        reasons.append("開店を示す動作語が確認できない")
    if not draft.get("body_excerpt") or len(str(draft.get("body_excerpt"))) < 40:
        reasons.append("本文根拠が不足")
    if not draft.get("source_url"):
        reasons.append("主出典URLがない")
    domains = config.get("allowed_domains", [])
    if not user_verified_social_exception:
        if not isinstance(domains, list) or not domains:
            reasons.append("店舗公式情報源の許可ドメインが未設定")
        else:
            domains = [str(x).lower().strip().rstrip(".") for x in domains if str(x).strip()]
            if not allowed_host(draft.get("source_url"), domains):
                reasons.append("主出典が許可済み公式ドメインではない")
    # 自動公開の根拠にできるのは主出典だけ。まとめサイト・地域メディア等の
    # 補助出典が混在しても、それらを根拠にせず、主出典の公式性と正常性を個別確認する。
    primary_url = str(draft.get("source_url") or "").strip()
    sources = draft.get("source_urls")
    if not isinstance(sources, list) or not sources:
        reasons.append("出典一覧がない")
    elif not any(
        isinstance(source, dict)
        and str(source.get("url") or "").strip() == primary_url
        for source in sources
    ):
        reasons.append("主出典が出典一覧に含まれていない")
    checks = draft.get("source_link_checks")
    if not isinstance(checks, list) or not checks:
        reasons.append("主出典URLの正常確認記録がない")
    else:
        checked = {
            str(x.get("url") or "").strip(): x
            for x in checks if isinstance(x, dict)
        }
        primary_check = checked.get(primary_url, {})
        if user_verified_social_exception:
            if (
                not primary_url
                or primary_check.get("status") != "manual_verified"
                or primary_check.get("final_url") != primary_url
            ):
                reasons.append("運営者確認済みInstagram出典の記録が一致しない")
        elif (
            not primary_url
            or primary_check.get("status") != "ok"
            or not allowed_host(primary_check.get("final_url"), domains)
        ):
            reasons.append("主出典URLが正常確認済みで、転送先も許可済み公式ドメインではない")
    published = parse_date(draft.get("published_date"))
    event = parse_date(draft.get("event_date"))
    if draft.get("source_record_type") == "official_shop_listing":
        checked = parse_date(draft.get("source_checked_at"))
        if not checked or (today - checked).days < 0 or (today - checked).days > 3:
            reasons.append("公式新店一覧の確認日時が直近3日以内ではない")
    elif not user_verified_social_exception and (
        not published or (today - published).days < 0 or (today - published).days > 30
    ):
        reasons.append("記事公開日が直近30日以内の有効日付ではない")
    # 公式店舗一覧は直近3日以内に再確認できている場合に限り、
    # 開店後30日まで記事化できる。一般記事/RSS候補は従来どおり7日以内。
    past_window_days = 30 if draft.get("source_record_type") == "official_shop_listing" else 7
    if not event or (event - today).days > 60 or (today - event).days > past_window_days:
        reasons.append("開店日が不明、または対象期間外")
    if event and draft.get("opening_status_evidence") == "実施済み表現あり" and event > today:
        reasons.append("実施済み表現と未来の開店日が矛盾")
    if event and draft.get("opening_status_evidence") == "予定表現あり" and event < today:
        reasons.append("開店予定表現と過去の開店日が矛盾")
    if not re.match(r"^https://", str(draft.get("source_url") or "")):
        reasons.append("主出典URLがHTTPSではない")
    return list(dict.fromkeys(reasons))

def store_identity_key(article, default_prefecture_id="yamaguchi"):
 prefecture_id=str(article.get("prefecture_id") or default_prefecture_id).strip()
 municipality=str(article.get("municipality") or "").strip()
 name=unicodedata.normalize("NFKC",str(article.get("store_name") or "").strip()).casefold()
 name=re.sub(r"[\s　・「」『』（）()【】、。，,.：:!！?？‐‑–—ー_/]+","",name)
 event=str(article.get("event_date") or "")[:10]
 if not municipality or len(name)<2 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",event):
  return None
 return (prefecture_id,municipality,name,event)

def main():
    enforce_publication_scope()
    drafts = read_json("drafts.json", {"drafts": []}).get("drafts", [])
    published = read_json("published.json", {"updated_at": "", "articles": []})
    legacy_policy = read_json("auto_opening_sources.json", {"allowed_domains": []})
    default_id, prefectures = load_prefecture_settings()
    if not isinstance(drafts, list) or not isinstance(published.get("articles"), list):
        raise SystemExit("候補または公開データの形式が不正です。自動公開を中止しました")
    existing = {}
    for raw_article in published["articles"]:
        scoped = normalize_article_prefecture(raw_article, PREFECTURE, default_id, allow_legacy_default=True)
        if scoped and scoped.get("id"):
            existing[str(scoped["id"])] = scoped
    existing_identity_keys = {
        key for key in (store_identity_key(x, default_id) for x in existing.values()) if key
    }
    now = datetime.now(JST).isoformat()
    added = 0
    held = 0
    hold_reason_counts = {}
    for draft in drafts:
        if not isinstance(draft, dict) or not draft.get("id"):
            continue
        aid = str(draft["id"])
        prefecture_id = candidate_prefecture_id(draft, default_id)
        prefecture, policy = prefecture_policy(prefecture_id, prefectures, legacy_policy)
        if not prefecture.get("enabled") or not prefecture.get("collection_enabled") or not policy.get("enabled"):
            continue
        draft = dict(draft)
        scoped_draft = normalize_article_prefecture(draft, prefecture, default_id, allow_legacy_default=True)
        if not scoped_draft:
            held += 1
            hold_reason_counts["別の都道府県の候補"] = hold_reason_counts.get("別の都道府県の候補", 0) + 1
            continue
        draft = scoped_draft
        draft["prefecture_id"] = prefecture_id
        draft["prefecture_name"] = prefecture["name"]
        policy_for_candidate = {"allowed_domains": policy.get("allowed_domains", [])}
        if aid in existing:
            continue
        identity_key = store_identity_key(draft, default_id)
        if identity_key and identity_key in existing_identity_keys:
            held += 1
            hold_reason_counts["同一店舗・同一開店日の公開記事が既に存在"] = hold_reason_counts.get("同一店舗・同一開店日の公開記事が既に存在", 0) + 1
            print(f"自動公開保留: {aid} / 同一店舗・同一開店日の公開記事が既に存在")
            continue
        reasons = eligible_reasons(draft, policy_for_candidate, prefecture=prefecture)
        if reasons:
            # Candidate remains unpublished and available for human review.
            held += 1
            for reason in reasons:
                hold_reason_counts[reason] = hold_reason_counts.get(reason, 0) + 1
            print(f"自動公開保留: {aid} / " + "、".join(reasons))
            continue
        event = parse_date(draft["event_date"])
        article = dict(draft)
        article.update({
            "prefecture_id": prefecture_id,
            "prefecture_name": prefecture["name"],
            "title": str(draft["store_name"]).strip() + "が" + ("オープン予定" if event > datetime.now(JST).date() else "オープン"),
            "store_name": str(draft["store_name"]).strip(),
            "address": str(draft["address"]).strip(),
            "municipality": str(draft["municipality"]).strip(),
            "area": [str(draft["municipality"]).strip()],
            "municipality_group": str(draft["municipality"]).strip(),
            "municipality_status": "公式情報で確認済み",
            "business_status": "開店予定" if event > datetime.now(JST).date() else "営業中",
            "body": str(draft["body_excerpt"]).strip(),
            "summary": str(draft["body_excerpt"]).strip()[:180],
            "body_excerpt": str(draft["body_excerpt"]).strip()[:180],
            "review_flags": [],
            "status": "公開済み",
            "published_at": now,
            "approved_at": now,
            "auto_publication": {
                "type": "new_opening",
                "policy_version": 1,
                "source_domains": [host_of(draft.get("source_url"))],
                "published_at": now,
            },
        })
        article.pop("review_flags", None)
        existing[aid] = article
        if identity_key: existing_identity_keys.add(identity_key)
        added += 1
        print(f"新規オープン自動公開: {aid}")
    if added:
        published["articles"] = sorted(existing.values(), key=lambda x: (x.get("published_date", ""), x.get("title", "")), reverse=True)
        published["updated_at"] = now
        (DATA / "published.json").write_text(json.dumps(published, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"新規オープン自動公開: {added}件 / 条件不足で保留: {held}件")
    if hold_reason_counts:
        print("保留理由別件数:")
        for reason, count in sorted(hold_reason_counts.items(), key=lambda item: (-item[1], item[0])):
            print(f"- {reason}: {count}件")
    if added == 0:
        print("自動公開対象はありません。条件不足の候補は人による確認待ちのままです。")

if __name__ == "__main__":
    main()
