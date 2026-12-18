#!/usr/bin/env python3
"""Compare the 2026 MLIT pilot municipality review data with the production master.

This is a read-only validation. It never modifies municipality_master.json.
"""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REVIEW = ROOT / "data" / "municipality_master_2026_pilot_review.json"
DEFAULT_MASTER = ROOT / "data" / "municipality_master.json"
EXPECTED = {"31": ("鳥取県", 19), "32": ("島根県", 19), "35": ("山口県", 19)}


def load(path):
    with Path(path).open(encoding="utf-8") as handle:
        return json.load(handle)


def validate(review, master):
    errors = []
    if review.get("schema_version") != 2:
        errors.append("review schema_version must be 2")
    if review.get("dataset_date") != "2026-01-01":
        errors.append("unexpected 2026 dataset date")
    if review.get("publication_allowed") is not False:
        errors.append("review data must remain publication-disabled")
    if review.get("production_master_replaced") is not False:
        errors.append("production master must not be replaced")
    rows = review.get("records", [])
    if len(rows) != 57 or review.get("record_count") != 57:
        errors.append(f"expected 57 review rows, got {len(rows)}")
    if review.get("prefecture_count") != 3:
        errors.append("expected exactly three pilot prefectures")

    by_pref = defaultdict(list)
    seen_codes = set()
    seen_legacy = set()
    for row in rows:
        pref_code = str(row.get("prefecture_code", ""))
        pref_name, _ = EXPECTED.get(pref_code, ("", 0))
        if not pref_name or row.get("prefecture_name") != pref_name:
            errors.append(f"unexpected prefecture mapping: {pref_code}/{row.get('prefecture_name')}")
        code = str(row.get("municipality_code", ""))
        legacy = str(row.get("legacy_code", ""))
        name = str(row.get("municipality_name", "")).strip()
        if len(code) != 5 or not code.isdigit():
            errors.append(f"invalid N03 municipality code: {code}")
        if len(legacy) != 6 or not legacy.isdigit():
            errors.append(f"invalid legacy local-government code: {legacy}")
        if not name:
            errors.append("empty municipality name")
        if code in seen_codes:
            errors.append(f"duplicate N03 municipality code: {code}")
        if legacy in seen_legacy:
            errors.append(f"duplicate legacy code: {legacy}")
        seen_codes.add(code)
        seen_legacy.add(legacy)
        by_pref[pref_code].append(row)

    for code, (name, expected_count) in EXPECTED.items():
        rows_for_pref = by_pref.get(code, [])
        names = [row.get("municipality_name") for row in rows_for_pref]
        if len(rows_for_pref) != expected_count:
            errors.append(f"{name}: expected {expected_count} rows, got {len(rows_for_pref)}")
        if len(names) != len(set(names)):
            errors.append(f"{name}: duplicate municipality names")

    master_rows = master.get("records", [])
    if master.get("prefecture_count") != 47 or len(master_rows) < 1700:
        errors.append("production master is incomplete")
    master_index = {
        (str(row.get("prefecture_code", "")), str(row.get("name", ""))): str(row.get("code", ""))
        for row in master_rows
    }
    matched = 0
    for row in rows:
        key = (str(row.get("prefecture_code", "")), str(row.get("municipality_name", "")))
        actual = master_index.get(key)
        if actual is None:
            errors.append(f"not found in production master: {key[0]} {key[1]}")
        elif actual != str(row.get("legacy_code", "")):
            errors.append(f"legacy code mismatch for {key[1]}: review={row.get('legacy_code')} master={actual}")
        else:
            matched += 1

    summary = {
        "status": "passed" if not errors else "failed",
        "review_rows": len(rows),
        "matched_production_records": matched,
        "prefectures": {EXPECTED[k][0]: len(by_pref.get(k, [])) for k in EXPECTED},
        "production_master_modified": False,
        "publication_allowed": False,
        "errors": errors,
    }
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--review", default=str(DEFAULT_REVIEW))
    parser.add_argument("--master", default=str(DEFAULT_MASTER))
    parser.add_argument("--report", default="")
    args = parser.parse_args()
    summary = validate(load(args.review), load(args.master))
    if args.report:
        Path(args.report).write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
