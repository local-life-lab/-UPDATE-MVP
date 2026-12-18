#!/usr/bin/env python3
"""Create a non-blocking quality report for already published store articles."""
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0, str(ROOT / "scripts"))
from prefecture_runtime import get_runtime_prefecture, get_data_file
PREFECTURE = get_runtime_prefecture()
PUBLISHED = get_data_file("published.json", PREFECTURE)
REPORT = get_data_file("published_quality_report.json", PREFECTURE)


def normalize(value):
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"[\\s　・「」『』【】（）()\\[\\]_-]+", "", value)


def audit_article(article):
    issues = []
    store_name = str(article.get("store_name") or "").strip()
    evidence = str(article.get("identity_evidence_text") or "").strip()
    if store_name and not evidence:
        issues.append("店舗名の確認根拠文がない")
    elif store_name and normalize(store_name) not in normalize(evidence):
        issues.append("店舗名が保存済みの確認根拠文に見つからない")
    title = str(article.get("title") or "").strip()
    if not title:
        issues.append("記事タイトルがない")
    source_url = str(article.get("source_url") or "").strip()
    if not source_url.startswith(("https://", "http://")):
        issues.append("主出典URLがない、またはHTTP(S)ではない")
    return {
        "id": str(article.get("id") or ""),
        "title": title,
        "store_name": store_name,
        "municipality": str(article.get("municipality") or ""),
        "source_url": source_url,
        "issues": issues,
    }


def build_report(data, note=None):
    articles = data.get("articles", []) if isinstance(data, dict) else []
    rows = [audit_article(x) for x in articles if isinstance(x, dict)]
    flagged = [row for row in rows if row["issues"]]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "report_only",
        "published_article_count": len(rows),
        "flagged_article_count": len(flagged),
        "flagged_articles": flagged,
        "note": note or "このレポートは確認用です。公開データの変更・非公開化は行いません。",
    }


def main():
    if PREFECTURE.get("review_only_mode"):
        # Review-only prefectures intentionally have no published.json.
        # Do not create or infer published content for these prefectures.
        data = {"articles": []}
        note = "レビュー専用県のため公開済み記事はありません。公開品質監査は対象外です。候補はすべて未確認・公開禁止のままです。"
        print(f"{PREFECTURE['name']}: レビュー専用のため公開済み記事監査をスキップ")
    else:
        data = json.loads(PUBLISHED.read_text(encoding="utf-8"))
        note = None
    report = build_report(data, note=note)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(f"公開記事品質点検: {report['published_article_count']}件中{report['flagged_article_count']}件に確認項目")
    for article in report["flagged_articles"]:
        print(f"- {article['title']}: {'、'.join(article['issues'])}")


if __name__ == "__main__":
    main()
