#!/usr/bin/env python3
"""Publish six-item official candidates into prefecture-isolated data.

This is the shared publication stage of the national common engine. It
re-evaluates the gate instead of trusting inbox labels, publishes only into
prefectures that are explicitly activated, and never merges another
prefecture's articles. Human-approved publication remains in
publish_approved.py; this stage handles only auto_publish_ready records.
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from national_publication_gate import annotate_publication_gate, clean
from official_corroboration import apply_corroboration
from prefecture_engine import activation_readiness, municipalities_for

JST = timezone(timedelta(hours=9))
STATUS_MAP = {"開店済み": "営業中"}
CATEGORY_MAP = {
    "開店予定": "新店・開店", "営業中": "新店・開店",
    "閉店予定": "閉店", "閉店済み": "閉店",
    "移転予定": "移転", "移転済み": "移転",
    "リニューアル予定": "リニューアル", "リニューアル済み": "リニューアル",
}


def load_json(path, fallback):
    path = Path(path)
    if not path.exists():
        return fallback
    return json.loads(path.read_text(encoding="utf-8"))


def article_id(prefecture_id, values):
    key = "|".join([
        prefecture_id, values["source_url"], values["store_name"],
        values["event_date"], values["municipality"],
    ])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def candidate_to_article(candidate, prefecture, now):
    values = candidate["six_item_values"]
    status = STATUS_MAP.get(values["business_status"], values["business_status"])
    title = clean(candidate.get("title"))
    if values["municipality"] not in title:
        title = f"【{values['municipality']}】{title}"
    event = values["event_date"]
    summary = (
        f"{values['store_name']}は{prefecture['name']}{values['municipality']}で"
        f"{event}に{values['business_status']}の情報が公式情報で確認できます。"
    )
    return {
        "id": article_id(prefecture["id"], values),
        "prefecture_id": prefecture["id"],
        "prefecture_name": prefecture["name"],
        "title": title,
        "suggested_headline": title,
        "category": [CATEGORY_MAP.get(status, "新店・開店")],
        "published_date": values["published_date"],
        "event_date": event,
        "area": [values["municipality"]],
        "municipality": values["municipality"],
        "municipality_status": "確認済み",
        "store_name": values["store_name"],
        "address": clean(candidate.get("store_address") or candidate.get("address")),
        "industry": candidate.get("industry", "その他店舗"),
        "source_name": clean(candidate.get("source_name")),
        "source_url": values["source_url"],
        "source_urls": [{
            "source_name": clean(candidate.get("source_name")),
            "url": values["source_url"],
        }],
        "body": summary,
        "summary": summary,
        "content_type": "店舗・商業施設",
        "status": "公開済み",
        "business_status": status,
        "review_flags": [],
        "approved_at": now,
        "published_at": now,
        "approval_type": "auto_six_item_official",
        "official_source_basis": candidate.get("official_source_basis", ""),
        "official_corroboration_url": candidate.get("official_corroboration_url", ""),
        "six_item_checks": candidate.get("six_item_checks", {}),
    }


def default_fetcher(url):
    from collect_rss import fetch_article_excerpt
    return fetch_article_excerpt(url)


def publish_ready(inbox_dir, root=ROOT, dry_run=False, now=None,
                  corroboration_fetcher=None, corroboration_limit=60):
    root = Path(root)
    now = now or datetime.now(JST).isoformat()
    catalog = load_json(root / "data" / "prefecture_catalog.json", {"prefectures": []})
    config = load_json(root / "data" / "prefecture_config.json", {"prefectures": {}})
    catalog_by_id = {item["id"]: item for item in catalog.get("prefectures", [])}
    report = {"dry_run": dry_run, "prefectures": {}, "published_count": 0,
              "skipped_not_ready_count": 0, "skipped_not_activated_count": 0,
              "diagnostics": {"missing_item_counts": {}, "reason_counts": {},
                              "with_official_links": 0,
                              "without_official_links": 0,
                              "corroboration_attempted": 0,
                              "corroboration_matched": 0}}

    for prefecture_id, prefecture in sorted(config.get("prefectures", {}).items()):
        inbox_path = Path(inbox_dir) / f"{prefecture_id}.json"
        if not inbox_path.exists():
            continue
        payload = load_json(inbox_path, {"candidates": []})
        candidates = payload.get("candidates", [])
        readiness = activation_readiness(prefecture, catalog_by_id.get(prefecture_id))
        municipalities = prefecture.get("municipalities") or municipalities_for(
            prefecture["name"]
        )
        ready_articles = []
        not_ready = 0
        for candidate in candidates:
            # Never trust the inbox label alone; re-run the shared gate.
            checked = annotate_publication_gate(candidate, municipalities)
            if (checked.get("publication_decision") == "needs_approval"
                    and corroboration_limit > 0
                    and checked.get("official_link_candidates")):
                # Follow the official link; only a full store/date/movement
                # match on the official page can make this auto-ready.
                corroboration_limit -= 1
                report["diagnostics"]["corroboration_attempted"] += 1
                corroborated, url = apply_corroboration(
                    checked, corroboration_fetcher or default_fetcher)
                if url:
                    report["diagnostics"]["corroboration_matched"] += 1
                    checked = annotate_publication_gate(corroborated, municipalities)
                    checked["official_corroboration_url"] = url
            if checked.get("publication_decision") != "auto_publish_ready":
                not_ready += 1
                diag = report["diagnostics"]
                for item, ok in (checked.get("six_item_checks") or {}).items():
                    if not ok:
                        diag["missing_item_counts"][item] = \
                            diag["missing_item_counts"].get(item, 0) + 1
                for reason in checked.get("publication_gate_reasons") or []:
                    diag["reason_counts"][reason] = \
                        diag["reason_counts"].get(reason, 0) + 1
                if checked.get("official_link_candidates"):
                    diag["with_official_links"] += 1
                else:
                    diag["without_official_links"] += 1
                continue
            ready_articles.append(candidate_to_article(checked, prefecture, now))

        entry = {
            "candidate_count": len(candidates),
            "auto_publish_ready_count": len(ready_articles),
            "not_ready_count": not_ready,
            "activated": readiness["ready_for_publication"],
            "activation_blockers": readiness["blockers"],
            "new_article_count": 0,
        }
        report["skipped_not_ready_count"] += not_ready
        if not readiness["ready_for_publication"]:
            report["skipped_not_activated_count"] += len(ready_articles)
            report["prefectures"][prefecture_id] = entry
            continue

        if prefecture_id == config.get("default_prefecture"):
            published_path = root / "data" / "published.json"
        else:
            published_path = root / "data" / "regions" / prefecture_id / "published.json"
        published = load_json(published_path, {"updated_at": "", "articles": []})
        existing = published.get("articles", [])
        existing_ids = {article.get("id") for article in existing}
        existing_keys = {
            (article.get("source_url"), article.get("store_name"),
             article.get("event_date"))
            for article in existing
        }
        new_articles = [
            article for article in ready_articles
            if article["id"] not in existing_ids
            and (article["source_url"], article["store_name"],
                 article["event_date"]) not in existing_keys
        ]
        entry["new_article_count"] = len(new_articles)
        report["published_count"] += len(new_articles)
        if new_articles and not dry_run:
            merged = sorted(
                existing + new_articles,
                key=lambda article: (article.get("published_date", ""),
                                     article.get("title", "")),
                reverse=True,
            )
            published_path.parent.mkdir(parents=True, exist_ok=True)
            published_path.write_text(json.dumps(
                {"updated_at": now, "articles": merged},
                ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report["prefectures"][prefecture_id] = entry
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--inbox", default=str(ROOT / "data" / "national_discovery" / "inbox"))
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    report = publish_ready(args.inbox, args.root, dry_run=args.dry_run)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
