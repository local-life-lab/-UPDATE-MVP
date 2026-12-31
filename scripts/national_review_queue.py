#!/usr/bin/env python3
"""Build a phone-readable human review queue from national candidates.

Auto-publish-ready records do not need a human. The bottleneck is the
needs_approval pile, so this ranks it: cafe/restaurant first, candidates
missing only official backing before candidates missing many items, and
near-term events before distant ones. Each row carries a ready-made search
phrase for finding the store's official announcement.
"""
import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from national_publication_gate import clean

JST = timezone(timedelta(hours=9))

REASON_LABELS = {
    "missing_store_name": "店舗名が未確定",
    "missing_municipality": "市町村が未確定",
    "missing_published_date": "情報掲載日が不明",
    "missing_event_date": "開店・閉店などの日付が不明",
    "missing_business_status": "営業状況が未確定",
    "missing_source_url": "情報源URLが未解決",
    "official_source_not_verified": "公式情報の裏付けなし",
    "source_url_not_resolved_https": "出典URLが未解決",
    "routing_confidence_not_high": "所在地判定の確度が不足",
    "store_event_needs_review": "店舗の動きか要確認",
    "manual_hold": "手動保留中",
    "review_flags_present": "確認フラグあり",
    "duplicate_review_required": "重複確認が必要",
}

INDUSTRY_PRIORITY = {"カフェ": 0, "飲食店": 1, "美容": 2, "小売": 3, "サービス": 4}


def parse_date(value):
    try:
        return date.fromisoformat(clean(value)[:10])
    except ValueError:
        return None


def review_score(candidate, today):
    values = candidate.get("six_item_values") or {}
    checks = candidate.get("six_item_checks") or {}
    score = 0
    score += INDUSTRY_PRIORITY.get(candidate.get("industry"), 5) * 10
    score += sum(1 for ok in checks.values() if not ok) * 8
    if not candidate.get("official_source"):
        score += 4
    event = parse_date(values.get("event_date"))
    if event:
        days = abs((event - today).days)
        score += min(days // 7, 20)
    else:
        score += 20
    published = parse_date(values.get("published_date"))
    if published:
        score += min(max((today - published).days, 0) // 7, 10)
    return score


def queue_row(candidate, today):
    values = candidate.get("six_item_values") or {}
    store = values.get("store_name") or clean(candidate.get("store_name"))
    municipality = values.get("municipality") or ""
    prefecture = clean(candidate.get("prefecture_name"))
    search_phrase = " ".join(
        part for part in [store, prefecture, municipality, "公式", "オープン"] if part
    ) or clean(candidate.get("title"))
    reasons = [
        REASON_LABELS.get(reason, reason)
        for reason in candidate.get("publication_gate_reasons", [])
    ]
    return {
        "score": review_score(candidate, today),
        "prefecture_id": clean(candidate.get("prefecture_id")),
        "prefecture_name": prefecture,
        "municipality": municipality,
        "industry": candidate.get("industry", "その他店舗"),
        "title": clean(candidate.get("title")),
        "store_name": store,
        "event_date": values.get("event_date", ""),
        "business_status": values.get("business_status", ""),
        "published_date": values.get("published_date", ""),
        "source_name": clean(candidate.get("source_name")),
        "source_url": values.get("source_url") or clean(candidate.get("url")),
        "missing_reasons": reasons,
        "official_search_phrase": search_phrase,
        "official_search_url": "https://www.google.com/search?q=" + quote(search_phrase),
        "official_link_candidates": candidate.get("official_link_candidates") or [],
    }


def build_queue(inbox_dir, today=None, limit=100):
    today = today or datetime.now(JST).date()
    rows = []
    counts = {"auto_publish_ready": 0, "needs_approval": 0, "hold": 0}
    for path in sorted(Path(inbox_dir).glob("*.json")):
        if path.name in {"unclassified.json", "excluded.json"}:
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        for candidate in payload.get("candidates", []):
            decision = clean(candidate.get("publication_decision")) or "hold"
            if decision in counts:
                counts[decision] += 1
            if decision == "needs_approval" and not candidate.get("corroborated_duplicate"):
                rows.append(queue_row(candidate, today))
    rows.sort(key=lambda row: (row["score"], row["event_date"] or "9999-12-31",
                               row["title"]))
    return {"generated_for": today.isoformat(), "counts": counts,
            "queue_count": len(rows), "queue": rows[:limit]}


def render_markdown(report):
    lines = [
        "# 全国候補 審査キュー",
        "",
        f"自動公開対象 {report['counts']['auto_publish_ready']}件 / "
        f"承認待ち {report['counts']['needs_approval']}件 / "
        f"保留 {report['counts']['hold']}件",
        "",
        "上から順に確認すると、カフェ・飲食店で不足が少ない候補から片付きます。",
        "",
    ]
    for index, row in enumerate(report["queue"], start=1):
        place = row["prefecture_name"] + row["municipality"]
        lines += [
            f"## {index}. {row['title']}",
            "",
            f"- 地域・業種: {place} / {row['industry']}",
            f"- 日付・状況: {row['event_date'] or '不明'} / {row['business_status'] or '未確定'}",
            f"- 不足: {'、'.join(row['missing_reasons']) or 'なし'}",
            f"- 出典: [{row['source_name'] or '情報源'}]({row['source_url']})",
            f"- 公式確認の検索: [{row['official_search_phrase']}]({row['official_search_url']})",
        ]
        for link in row.get("official_link_candidates", [])[:3]:
            lines.append(f"- {link.get('kind', '公式候補')}: [{link.get('host', '')}]({link.get('url', '')})")
        lines.append("")
    if not report["queue"]:
        lines.append("承認待ち候補はありません。")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--inbox", default=str(ROOT / "data" / "national_discovery" / "inbox"))
    parser.add_argument("--json-output", default="")
    parser.add_argument("--markdown-output", default="")
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    report = build_queue(args.inbox, limit=args.limit)
    if args.json_output:
        Path(args.json_output).write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.markdown_output:
        Path(args.markdown_output).write_text(render_markdown(report), encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("counts", "queue_count")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
