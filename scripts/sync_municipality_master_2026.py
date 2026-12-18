#!/usr/bin/env python3
"""Build a review-only municipality master candidate from MLIT N03 2026 prefecture ZIPs.

The current production master is never overwritten. N03_007 is retained as a
five-digit code; the legacy six-digit code is preserved only when an exact
prefecture/name match exists in the current master.
"""
import argparse
import json
import re
import urllib.request
import zipfile
import io
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data" / "prefecture_catalog.json"
CURRENT = ROOT / "data" / "municipality_master.json"
OUTPUT = ROOT / "data" / "municipality_master_2026_review.json"
SOURCE_PAGE = "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N03-2026.html"
BASE_URL = "https://nlftp.mlit.go.jp/ksj/gml/data/N03/N03-2026/N03-20260101_{code}_GML.zip"


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def decode_xml_document(xml_bytes):
    """Decode GML/XML using its BOM or declared encoding before parsing."""
    if xml_bytes.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        encoding = "utf-32"
    elif xml_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    else:
        declaration = re.search(
            br"encoding\s*=\s*\x22([^\x22]+)\x22",
            xml_bytes[:512],
            re.IGNORECASE,
        )
        if declaration is None:
            declaration = re.search(
                br"encoding\s*=\s*'([^']+)'",
                xml_bytes[:512],
                re.IGNORECASE,
            )
        encoding = declaration.group(1).decode("ascii") if declaration else "utf-8-sig"

    text = xml_bytes.decode(encoding)
    # ElementTree cannot parse a Unicode string that still declares a byte encoding.
    text = re.sub(
        r"\s+encoding\s*=\s*(?:\x22[^\x22]+\x22|'[^']+')",
        "",
        text,
        count=1,
        flags=re.IGNORECASE,
    )
    return text

def parse_gml(xml_bytes, legacy_by_name=None):
    legacy_by_name = legacy_by_name or {}
    root = ET.fromstring(decode_xml_document(xml_bytes))
    records = {}
    for feature in root.iter():
        values = {}
        for child in feature:
            key = local_name(child.tag)
            aliases = {
                'prefectureName': 'N03_001',
                'municipalityName': 'N03_004',
                'wardName': 'N03_005',
                'administrativeAreaCode': 'N03_007',
                'N03_001': 'N03_001',
                'N03_004': 'N03_004',
                'N03_005': 'N03_005',
                'N03_007': 'N03_007',
            }
            field = aliases.get(key)
            if field:
                values[field] = (child.text or '').strip()
        pref = values.get('N03_001', '')
        municipality = values.get('N03_004', '')
        ward = values.get('N03_005', '')
        code5 = re.sub(r'\D', '', values.get('N03_007', ''))
        if not pref or not municipality or len(code5) != 5:
            continue
        names = [(municipality, "municipality")]
        if ward:
            names.append((municipality + ward, "designated_city_ward"))
        for name, kind in names:
            key = (pref, name)
            old = legacy_by_name.get(key, {})
            records[key] = {
                "code": old.get("code", ""),
                "code_5digit": code5,
                "prefecture_code": code5[:2],
                "prefecture_name": pref,
                "name": name,
                "full_name": name,
                "type": kind,
                "kana": old.get("kana", ""),
            }
    return list(records.values())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(OUTPUT))
    parser.add_argument("--prefecture-codes", default=",".join(f"{i:02d}" for i in range(1, 48)))
    parser.add_argument("--base-url", default=BASE_URL)
    args = parser.parse_args()
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    current = json.loads(CURRENT.read_text(encoding="utf-8"))
    legacy = {(r.get("prefecture_name"), r.get("name")): r for r in current.get("records", [])}
    prefecture_names = {p["code"]: p["name"] for p in catalog["prefectures"]}
    all_records = []
    fetched = []
    for code in [x.strip() for x in args.prefecture_codes.split(",") if x.strip()]:
        if code not in prefecture_names:
            raise SystemExit(f"Unknown prefecture code: {code}")
        url = args.base_url.format(code=code)
        request = urllib.request.Request(url, headers={"User-Agent": "local-life-lab/municipality-master-review"})
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = response.read()
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            xml_names = [n for n in archive.namelist() if n.lower().endswith((".gml", ".xml"))]
            if not xml_names:
                raise SystemExit(f"No GML/XML found in {url}")
            records = []
            for name in xml_names:
                records.extend(parse_gml(archive.read(name), legacy))
        if not any(r["prefecture_code"] == code for r in records):
            raise SystemExit(f"No municipality records parsed for prefecture code {code}")
        all_records.extend(records)
        fetched.append({"prefecture_code": code, "prefecture_name": prefecture_names[code], "record_count": len(records), "source_url": url})
    unique = {(r["prefecture_name"], r["name"]): r for r in all_records}
    records = sorted(unique.values(), key=lambda r: (r["prefecture_code"], r["name"]))
    if len(records) < 50:
        raise SystemExit(f"Validation failed: only {len(records)} records")
    review = {
        "schema_version": 2,
        "status": "取得・解析済み／差分確認待ち",
        "dataset_date": "2026-01-01",
        "source": {"name": "国土交通省 国土数値情報 行政区域データ 2026", "official_page": SOURCE_PAGE, "license": "CC BY 4.0"},
        "publication_allowed": False,
        "production_master_replaced": False,
        "record_count": len(records),
        "prefecture_count": len({r["prefecture_code"] for r in records}),
        "fetched_prefectures": fetched,
        "notes": [
            "N03_007は5桁コードとしてcode_5digitに保存。",
            "既存マスターの6桁コードとカナは都道府県名・市区町村名の完全一致時のみ引き継ぐ。",
            "本ファイルはレビュー用候補であり、data/municipality_master.jsonを自動置換しない。",
            "行政区域データの二次利用条件・国土地理院承認要否は公開前に確認する。"
        ],
        "records": records
    }
    Path(args.output).write_text(json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in review.items() if k != "records"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
