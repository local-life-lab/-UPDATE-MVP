#!/usr/bin/env python3
"""Read-only readiness audit for future Shimane auto-publication.

This report never approves, publishes, or changes candidate records. It identifies
which evidence is still missing before a separately reviewed publishing policy
could be considered.
"""
import argparse
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

REVIEW_ONLY = "未確認・公開禁止"
PASSED = "査定通過・人手確認必須"


def https_host(url):
    try:
        parsed = urlsplit(str(url or "").strip())
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            return ""
        return parsed.hostname.lower().rstrip(".")
    except ValueError:
        return ""


def build_report(audit, allowed_domains):
    if audit.get("prefecture") != "島根県" or audit.get("mode") != "read_only_source_audit":
        raise ValueError("input must be a read-only Shimane source audit")
    if audit.get("publication_enabled") is not False:
        raise ValueError("publication must be disabled in source audit")

    allowed = {str(x).strip().lower().rstrip(".") for x in allowed_domains if str(x).strip()}
    counts = Counter()
    reason_counts = Counter()
    total = 0

    for source in audit.get("sources", []):
        source_host = https_host(source.get("source_url"))
        for candidate in source.get("candidates", []):
            total += 1
            counts["候補総数"] += 1
            appraisal = candidate.get("appraisal") or {}
            decision = appraisal.get("decision", "保留")
            if decision == PASSED:
                counts["査定通過・人手確認必須"] += 1
            elif decision == "除外":
                counts["除外"] += 1
            else:
                counts["保留"] += 1

            blockers = []
            if candidate.get("status") != REVIEW_ONLY:
                blockers.append("候補ステータスが未確認・公開禁止ではない")
            if decision != PASSED:
                blockers.append("共通査定を通過していない")
            if candidate.get("detail_status") != "本文取得":
                blockers.append("記事本文を正常取得できていない")
            body = str(candidate.get("body_excerpt") or "").strip()
            if len(body) < 100:
                blockers.append("本文根拠が100文字未満")
            if not candidate.get("title") or len(str(candidate.get("title")).strip()) < 3:
                blockers.append("記事タイトルが不足")
            article_host = https_host(candidate.get("url"))
            if not article_host or not source_host or article_host != source_host:
                blockers.append("記事URLと公式情報源のHTTPSドメインが一致しない")
            if not source_host or not any(source_host == d or source_host.endswith("." + d) for d in allowed):
                blockers.append("自動公開許可ドメインとして登録されていない")
            if not appraisal.get("municipality"):
                blockers.append("島根県内の市町村を確定できていない")
            if not appraisal.get("event_date"):
                blockers.append("店舗の変更日を特定できていない")
            identity = candidate.get("store_identity") or {}
            if identity.get("store_name_extraction_status") != "単一候補" or not identity.get("store_name"):
                blockers.append("店舗名を一意に抽出できていない")
            if (
                identity.get("address_extraction_status") != "住所形式を抽出"
                or not identity.get("address")
                or identity.get("municipality") != appraisal.get("municipality")
            ):
                blockers.append("島根県内の番地付き店舗住所を一意に抽出・照合できていない")
            # Extraction is evidence for a reviewer, not proof of a real,
            # independent, currently operating store.
            blockers.append("店舗の実在・独立店舗性を人手で確認する必要がある")
            blockers.append("記事URLの独立したリンク正常性チェック記録がない")
            blockers.append("公開記事との重複照合・公開後監視の証跡がない")

            if blockers:
                counts["自動公開不可"] += 1
                for blocker in blockers:
                    reason_counts[blocker] += 1
            else:
                # Deliberately unreachable until the evidence schema is expanded.
                counts["追加検証候補"] += 1

    return {
        "schema_version": 1,
        "prefecture": "島根県",
        "mode": "read_only_auto_publication_readiness_audit",
        "publication_enabled": False,
        "auto_publication_enabled": False,
        "approval_required": True,
        "candidate_count": total,
        "counts": dict(counts),
        "blocker_counts": dict(sorted(reason_counts.items(), key=lambda x: (-x[1], x[0]))),
        "automatic_publication_candidate_count": 0,
        "safety_note": (
            "準備状況の集計専用。候補の承認・公開・公開データ変更は行わない。"
            "査定通過候補も人手確認必須のまま。必要な証拠項目の実装と実データ検証が完了するまで"
            "島根県の自動公開を有効化しない。"
        ),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--allowlist", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    audit = json.loads(Path(args.input).read_text(encoding="utf-8"))
    config = json.loads(Path(args.allowlist).read_text(encoding="utf-8"))
    report = build_report(audit, config.get("allowed_domains", []))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"島根県自動公開準備監査: 候補{report['candidate_count']}件 / "
        f"自動公開可能0件 / 公開機能は無効のまま"
    )


if __name__ == "__main__":
    main()
