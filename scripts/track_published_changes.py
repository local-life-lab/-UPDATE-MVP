#!/usr/bin/env python3
"""Flag possible status changes to already published stores; never edits public records."""
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from generate_drafts import duplicate_store_entity, clean_text
from prefecture_runtime import get_runtime_prefecture, get_data_file
PREFECTURE = get_runtime_prefecture()
DRAFTS = get_data_file("drafts.json", PREFECTURE)
PUBLISHED = get_data_file("published.json", PREFECTURE)
CHANGE_CATEGORIES = {"閉店", "移転", "リニューアル"}


def normalize_url(value):
    try:
        parts = urlsplit(str(value or "").strip())
        if (parts.scheme not in ("http", "https") or not parts.hostname
                or parts.username or parts.password):
            return ""
        query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                 if k.lower() not in {"fbclid", "gclid", "yclid", "mc_cid", "mc_eid"}
                 and not k.lower().startswith("utm_")]
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(),
                           parts.path.rstrip("/") or "/", urlencode(query), ""))
    except ValueError:
        return ""


def store_names(article):
    title = article.get("title", "")
    # Search both the short excerpt and full body. Excerpts can omit the branch
    # name when truncated, so relying on only one field creates false negatives.
    body = " ".join(str(article.get(key, "") or "") for key in ("body_excerpt", "body"))
    names = set(duplicate_store_entity(title, body))
    # Explicitly quoted shop names are a reliable additional signal when headlines
    # include municipality or editorial wording that the generic extractor retains.
    for text in (title, body):
        for match in re.findall(r"[「『]([^」』]{2,30})[」』]", str(text or "")):
            value = re.sub(r"\s+", "", match).strip("・、。")
            if len(value) >= 2:
                names.add(value)

    # Preserve a full store name when the brand and branch suffix are separated
    # by whitespace, as in "長崎ちゃんめん 山口小郡店".
    store_chars = r"A-Za-z0-9一-龯ぁ-んァ-ヶー・＆&"
    for text in (title, body):
        for match in re.finditer(
            rf"([{store_chars}]{{2,24}})\s+([{store_chars}]{{2,12}}店)",
            str(text or ""),
        ):
            names.add(match.group(1) + match.group(2))

    # The generic extractor may return both a full brand/store name and its
    # shorter branch suffix (e.g. "Trial Yamaguchi-Ogori Store" and
    # "Yamaguchi-Ogori Store"). Keep only the longest candidates within this
    # article so two unrelated businesses in the same area cannot match on
    # a shared location suffix alone. Conservative false negatives are safer
    # than false change alerts; ambiguous cases remain for human review.
    normalized = {
        re.sub(r"[\s　・、。]", "", str(name)).strip()
        for name in names
        if len(re.sub(r"[\s　・、。]", "", str(name)).strip()) >= 2
    }
    return {
        name for name in normalized
        if not any(
            other != name and len(other) > len(name) and other.endswith(name)
            for other in normalized
        )
    }

def source_records(article):
    """Return deduplicated, HTTP(S)-only source references for human verification."""
    raw = article.get("source_urls")
    if not isinstance(raw, list):
        raw = []
    records = []
    seen = set()
    for item in raw:
        if isinstance(item, dict):
            original = str(item.get("url") or "").strip()
            name = clean_text(item.get("source_name", ""))
        elif isinstance(item, str):
            original = item.strip()
            name = ""
        else:
            continue
        normalized = normalize_url(original)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        records.append({
            "source_name": name or "情報源不明",
            "url": normalized,
        })

    # Older records may omit source_urls entirely. Use source_url only as a
    # fallback when no valid structured/listed source survived normalization;
    # when source_urls is present, it remains the authoritative source set.
    primary = normalize_url(article.get("source_url", ""))
    if not records and primary:
        records.append({
            "source_name": clean_text(article.get("source_name", "")) or "主出典",
            "url": primary,
        })
    return records


def municipality(article):
    value = clean_text(article.get("municipality", ""))
    if value:
        return value
    candidates = article.get("municipality_candidates", [])
    return clean_text(candidates[0]) if isinstance(candidates, list) and len(candidates) == 1 else ""


def field_comparison(old_value, new_value):
    """Compare only fields present on both records; missing values stay unknown."""
    old_text = clean_text(old_value)
    new_text = clean_text(new_value)
    if not old_text or not new_text:
        return {"status": "比較不可", "published": old_text, "candidate": new_text}
    return {
        "status": "一致" if old_text == new_text else "差異あり",
        "published": old_text,
        "candidate": new_text,
    }


def article_address(article):
    for key in ("address", "store_address", "location_address"):
        value = clean_text(article.get(key, ""))
        if value:
            return value
    return ""


def evidence_checklist(candidate, sources):
    """Report whether review inputs are present; presence is not factual verification."""
    fields = [
        ("情報源URL", bool(sources)),
        ("情報公開日", bool(clean_text(candidate.get("published_date", "")))),
        ("店舗の動作日", bool(clean_text(candidate.get("event_date", "")))),
        ("所在地（市町）", bool(municipality(candidate))),
        ("住所", bool(article_address(candidate))),
        ("営業状態", bool(clean_text(candidate.get("business_status", "")))),
    ]
    items = [
        {"label": label, "status": "記載あり" if present else "不足"}
        for label, present in fields
    ]
    return {
        "items": items,
        "present_count": sum(1 for _, present in fields if present),
        "total_count": len(fields),
        "missing": [label for label, present in fields if not present],
        "note": "記載状況の点検であり、内容の事実確認・公式確認を意味しません。",
    }


def category_values(article):
    """Normalize legacy string and current array category representations."""
    value = article.get("category", [])
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return set()
    return {clean_text(item) for item in value if clean_text(item)}


def find_status_changes(drafts, published):
    """Only exact store-name + same municipality matches are reported for human review."""
    alerts = []
    seen = set()
    for candidate in drafts:
        if candidate.get("status") != "未確認・公開禁止":
            continue
        new_categories = category_values(candidate) & CHANGE_CATEGORIES
        if not new_categories:
            continue
        new_town = municipality(candidate)
        new_names = store_names(candidate)
        new_url = normalize_url(candidate.get("source_url", ""))
        if not new_town or not new_names:
            continue
        for article in published:
            old_town = municipality(article)
            old_names = store_names(article)
            old_url = normalize_url(article.get("source_url", ""))
            if old_town != new_town or not (new_names & old_names):
                continue
            if new_url and old_url and new_url == old_url:
                continue
            old_categories = category_values(article)
            # Same status category is not a transition; avoid flagging duplicate coverage.
            changed = new_categories - old_categories
            if not changed:
                continue
            key = (str(article.get("id", "")), str(candidate.get("id", "")), tuple(sorted(changed)))
            if key in seen:
                continue
            seen.add(key)
            candidate_sources = source_records(candidate)
            comparison = {
                "municipality": field_comparison(old_town, new_town),
                "address": field_comparison(article_address(article), article_address(candidate)),
                "published_date": field_comparison(article.get("published_date", ""), candidate.get("published_date", "")),
                "event_date": field_comparison(article.get("event_date", ""), candidate.get("event_date", "")),
                "business_status": field_comparison(article.get("business_status", ""), candidate.get("business_status", "")),
            }
            checklist = evidence_checklist(candidate, candidate_sources)
            alert = {
                "published_title": article.get("title", "タイトル不明"),
                "published_id": article.get("id", ""),
                "published_status": article.get("business_status", "") or "状態記載なし",
                "candidate_title": candidate.get("title", "タイトル不明"),
                "candidate_id": candidate.get("id", ""),
                "candidate_status": "・".join(sorted(changed)),
                "matched_store_names": sorted(new_names & old_names),
                "field_comparison": comparison,
                "evidence_checklist": checklist,
                "municipality": new_town,
                "source_url": candidate_sources[0]["url"] if candidate_sources else "",
                "sources": candidate_sources,
            }
            alerts.append(alert)
            candidate.setdefault("published_change_candidates", []).append({
                "published_id": article.get("id", ""),
                "published_title": article.get("title", "タイトル不明"),
                "published_status": article.get("business_status", "") or "状態記載なし",
                "published_source_url": article.get("source_url", ""),
                "candidate_sources": candidate_sources,
                "field_comparison": comparison,
                "evidence_checklist": checklist,
                "possible_change": "・".join(sorted(changed)),
                "review_required": True,
            })
    return alerts


def render_markdown(alerts):
    lines = [
        "## 掲載済み店舗の状況変化チェック",
        "",
        f"- 照合した変更候補: {len(alerts)}件",
        "- 対象: 閉店・移転・リニューアル情報",
        "- 条件: 店舗名が一致し、市町も一致する候補のみ",
        "",
    ]
    if alerts:
        lines += ["### 人による確認が必要な可能性のある変更", ""]
        for item in alerts[:50]:
            lines += [
                f"- **{item['municipality']} / {item['published_title']}**",
                f"  - 掲載済み状態: {item['published_status']}",
                f"  - 新しい候補: {item['candidate_title']}",
                f"  - 変更候補: {item['candidate_status']}",
                f"  - 出典: {item['source_url'] or '確認できるURLなし'}",
            ]
            comparison_labels = {
                "address": "住所",
                "published_date": "情報公開日",
                "event_date": "店舗の動作日",
                "business_status": "営業状態",
            }
            differences = []
            for key, label in comparison_labels.items():
                result = item.get("field_comparison", {}).get(key, {})
                if result.get("status") == "差異あり":
                    differences.append(
                        f"{label}: 掲載済み「{result.get('published')}」"
                        f" / 候補「{result.get('candidate')}」"
                    )
            if differences:
                lines.append("  - 照合結果（差異あり）: " + "；".join(differences))
            else:
                lines.append("  - 住所・日付・営業状態: 差異なし、または比較に必要な情報不足")
            missing = item.get("evidence_checklist", {}).get("missing", [])
            if missing:
                lines.append("  - 候補に不足している確認項目: " + "、".join(missing))
            for source in item.get("sources", [])[:5]:
                lines.append(
                    f"  - 追加出典（{source['source_name']}）: {source['url']}"
                )
    else:
        lines.append("掲載済み店舗と一致する状況変化候補は見つかりませんでした。")
    lines += [
        "",
        "このチェックは候補の自動承認・公開記事の自動変更を行いません。"
        "同名店舗の誤一致もあり得るため、所在地・公式情報・日付を人が確認してください。",
    ]
    return "\n".join(lines)


def main():
    if PREFECTURE.get("review_only_mode"):
        # Review-only prefectures intentionally have no published.json.
        # Do not create or infer published content or change alerts for them.
        print(f"{PREFECTURE['name']}: レビュー専用のため掲載済み店舗の変更追跡をスキップ")
        return

    drafts_data = json.loads(DRAFTS.read_text(encoding="utf-8"))
    published_data = json.loads(PUBLISHED.read_text(encoding="utf-8"))
    drafts = drafts_data.get("drafts", [])
    published = published_data.get("articles", [])
    if not isinstance(drafts, list) or not isinstance(published, list):
        raise SystemExit("Invalid drafts/published schema")
    for draft in drafts:
        draft.pop("published_change_candidates", None)
    alerts = find_status_changes(drafts, published)
    DRAFTS.write_text(json.dumps(drafts_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = render_markdown(alerts)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(report + "\n")
    print(report)


if __name__ == "__main__":
    main()
