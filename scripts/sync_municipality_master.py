#!/usr/bin/env python3
"""Fetch and validate the official municipality workbook; never publish candidates."""
import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL_XLSX = "https://www.soumu.go.jp/main_content/000925835.xlsx"
OUTPUT = ROOT / "data" / "municipality_master_update_review.json"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=OFFICIAL_XLSX)
    parser.add_argument("--output", default=str(OUTPUT))
    args = parser.parse_args()
    try:
        import openpyxl
    except ImportError:
        raise SystemExit("openpyxl is required to parse the official XLSX")
    request = urllib.request.Request(args.url, headers={"User-Agent": "local-life-lab municipality master updater"})
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = response.read()
    workbook_path = ROOT / "data" / "_municipality_source.xlsx"
    workbook_path.write_bytes(payload)
    workbook = openpyxl.load_workbook(workbook_path, read_only=True, data_only=True)
    rows = []
    for sheet in workbook.worksheets:
        for values in sheet.iter_rows(values_only=True):
            cells = [str(value).strip() if value is not None else "" for value in values]
            joined = " ".join(cells)
            code_match = re.search(r"(?<!\d)(\d{5,6})(?!\d)", joined)
            if not code_match:
                continue
            names = [cell for cell in cells if re.search(r"(?:市|区|町|村)$", cell)]
            if not names:
                continue
            rows.append({"code": code_match.group(1).zfill(6), "row": cells})
    codes = {row["code"] for row in rows}
    if len(codes) < 1700:
        raise SystemExit(f"Validation failed: only {len(codes)} unique municipality codes found")
    review = {
        "status": "取得済み・変換レビュー待ち",
        "publication_allowed": False,
        "source_url": args.url,
        "record_count": len(codes),
        "note": "公式XLSXの取得・コード重複検査のみ。自動変換・本番マスター置換・公開処理は行わない。列構造の確定後に別途承認して反映する。",
        "records": rows,
    }
    Path(args.output).write_text(json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    workbook_path.unlink(missing_ok=True)
    print(json.dumps({k: v for k, v in review.items() if k != "records"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
