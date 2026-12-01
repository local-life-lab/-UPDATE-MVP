#!/usr/bin/env python3
"""Build a review-only, normalized Shimane candidate export.

The generated file is intended for a separately access-controlled store.
Do not commit generated candidate data to this public repository.
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ALLOWED_DECISIONS = {"査定通過・人手確認必須", "保留"}
REVIEW_STATUS = "未確認・公開禁止"


def stable_candidate_id(url):
    return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()[:20]


def build_candidate_store(report):
    if report.get("prefecture") != "島根県":
        raise ValueError("report must be for 島根県")
    if report.get("mode") != "read_only_source_audit":
        raise ValueError("report must be a read-only audit")
    if report.get("publication_enabled") is not False:
        raise ValueError("publication must remain disabled")

    by_url = {}
    for source in report.get("sources", []):
        for candidate in source.get("candidates", []):
            appraisal = candidate.get("appraisal") or {}
            decision = appraisal.get("decision", "保留")
            if decision not in ALLOWED_DECISIONS:
                continue
            url = (candidate.get("url") or "").strip()
            if not url.startswith("https://"):
                continue
            row = {
                "candidate_id": stable_candidate_id(url),
                "prefecture": "島根県",
                "source_id": source.get("source_id", ""),
                "source_name": candidate.get("source_name") or source.get("source_name", ""),
                "source_url": candidate.get("source_url") or source.get("source_url", ""),
                "title": candidate.get("title", ""),
                "url": url,
                "published_date": candidate.get("published_date", ""),
                "body_excerpt": candidate.get("body_excerpt", ""),
                "detail_status": candidate.get("detail_status", ""),
                "category": appraisal.get("category") or candidate.get("category", ""),
                "municipality": appraisal.get("municipality", ""),
                "municipality_basis": appraisal.get("municipality_basis", ""),
                "event_date": appraisal.get("event_date", ""),
                "decision": decision,
                "reasons": appraisal.get("reasons", []),
                "review_status": REVIEW_STATUS,
                "approval_required": True,
                "publication_allowed": False,
            }
            existing = by_url.get(url)
            # Prefer a passed appraisal over a hold if the same URL appears
            # in more than one official source index.
            if existing is None or (
                existing["decision"] == "保留"
                and decision == "査定通過・人手確認必須"
            ):
                by_url[url] = row

    candidates = sorted(
        by_url.values(),
        key=lambda item: (
            0 if item["decision"] == "査定通過・人手確認必須" else 1,
            item["published_date"] or "0000-00-00",
            item["title"],
        ),
        reverse=False,
    )
    return {
        "schema_version": 1,
        "generated_at": report.get("generated_at", datetime.now(timezone.utc).isoformat()),
        "prefecture": "島根県",
        "mode": "private_review_candidate_export",
        "source_audit_mode": report["mode"],
        "collection_enabled": False,
        "publication_enabled": False,
        "approval_required": True,
        "candidate_count": len(candidates),
        "candidates": candidates,
        "safety_note": (
            "候補確認専用。公開記事・承認データには接続しない。"
            "全件が未確認・公開禁止で、公開には別途人手承認が必要。"
            "このJSONを公開リポジトリへコミットしないこと。"
        ),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    report = json.loads(Path(args.input).read_text(encoding="utf-8"))
    store = build_candidate_store(report)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(store, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(f"島根県の確認候補: {store['candidate_count']}件（公開禁止）")


if __name__ == "__main__":
    main()
