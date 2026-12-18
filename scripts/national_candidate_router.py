"""Route raw store-news candidates to a national, review-only inbox.

This is an additive intake/reporting stage. It never changes regional drafts,
approval records, published data, or publication switches.
"""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = ROOT / "data" / "prefecture_catalog.json"
DEFAULT_CONFIG = ROOT / "data" / "prefecture_config.json"
DEFAULT_INPUTS = [
    ROOT / "data" / "source_checks.json",
    ROOT / "data" / "rss_candidates.json",
]
DEFAULT_OUTPUT = ROOT / "data" / "national_inbox"


def load_json(path, fallback=None):
    path = Path(path)
    if not path.exists():
        return fallback
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalize_url(value):
    try:
        parsed = urlsplit(clean(value))
        if not parsed.scheme or not parsed.netloc:
            return clean(value)
        query = [
            (key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True)
            if not key.lower().startswith("utm_")
            and key.lower() not in {"fbclid", "gclid", "yclid"}
        ]
        return urlunsplit((
            parsed.scheme.lower(), parsed.netloc.lower(),
            parsed.path.rstrip("/") or "/", urlencode(query), ""
        ))
    except (TypeError, ValueError):
        return clean(value)


def load_prefecture_index(catalog_path=DEFAULT_CATALOG, config_path=DEFAULT_CONFIG):
    catalog = load_json(catalog_path, {})
    config = load_json(config_path, {})
    entries = catalog.get("prefectures", [])
    by_id = {}
    by_name = {}
    for item in entries:
        prefecture_id = clean(item.get("id"))
        name = clean(item.get("name"))
        if prefecture_id and name:
            by_id[prefecture_id] = {"id": prefecture_id, "name": name, "code": clean(item.get("code"))}
            by_name[name] = prefecture_id

    municipalities = defaultdict(list)
    for prefecture_id, item in config.get("prefectures", {}).items():
        for town in item.get("municipalities", []):
            town = clean(town)
            if town:
                municipalities[town].append(prefecture_id)
    return by_id, by_name, municipalities


def classify_location(candidate, by_id, by_name, municipalities):
    """Return (prefecture_id, confidence, reason); never infer from publisher area."""
    title = clean(candidate.get("title"))
    body = clean(
        candidate.get("body_excerpt")
        or candidate.get("description")
        or candidate.get("summary")
    )
    address_fields = " ".join(clean(candidate.get(key)) for key in (
        "facility_address", "store_address", "address", "location"
    ))
    # A prefecture explicitly named in the headline is the strongest broad signal.
    title_matches = [name for name in by_name if name in title]
    if len(title_matches) == 1:
        name = title_matches[0]
        return by_name[name], "high", f"見出しに{ name }を明記"
    if len(title_matches) > 1:
        return "", "unclassified", "見出しに複数の都道府県名"

    # Explicit address fields are more reliable than general article narrative.
    address_matches = [name for name in by_name if name in address_fields]
    if len(address_matches) == 1:
        name = address_matches[0]
        return by_name[name], "high", f"住所欄に{ name }を明記"
    if len(address_matches) > 1:
        return "", "unclassified", "住所欄に複数の都道府県名"

    # A full prefecture + municipality expression in the article body is an
    # address-like signal. A publisher's feed area is deliberately ignored.
    body_matches = []
    for name in by_name:
        if re.search(re.escape(name) + r".{0,18}?(?:市|区|町|村)", body):
            body_matches.append(name)
    if len(body_matches) == 1:
        name = body_matches[0]
        return by_name[name], "high", f"本文の所在地表記から{ name }を確認"
    if len(body_matches) > 1:
        return "", "unclassified", "本文に複数の都道府県の所在地候補"

    # Municipality-only matching is allowed only for prefectures whose complete
    # municipality lists are configured. It is a medium-confidence routing hint.
    town_matches = []
    for town, prefecture_ids in municipalities.items():
        if town in title:
            town_matches.extend(prefecture_ids)
    town_matches = sorted(set(town_matches))
    if len(town_matches) == 1:
        prefecture_id = town_matches[0]
        return prefecture_id, "medium", "見出しの市町村名が設定済み自治体と一致"
    if len(town_matches) > 1:
        return "", "unclassified", "市町村名が複数県で一致"

    return "", "unclassified", "店舗所在地を特定できない"


def read_candidates(input_paths):
    rows = []
    for path in input_paths:
        payload = load_json(path, {})
        candidates = payload.get("candidates", []) if isinstance(payload, dict) else []
        if not isinstance(candidates, list):
            continue
        for row in candidates:
            if isinstance(row, dict):
                item = dict(row)
                item.setdefault("intake_file", Path(path).name)
                rows.append(item)
    return rows


def route_candidates(candidates, by_id, by_name, municipalities):
    routed = defaultdict(dict)
    unclassified = {}
    # Track normalized URLs across every prefecture bucket. A URL must never
    # remain routed to one prefecture when another record assigns it elsewhere.
    seen = {}
    for candidate in candidates:
        url = clean(candidate.get("url"))
        title = clean(candidate.get("title"))
        if not url or not title:
            continue
        key = normalize_url(url) or f"title:{title}"
        prefecture_id, confidence, reason = classify_location(
            candidate, by_id, by_name, municipalities
        )
        record = dict(candidate)
        record.update({
            "prefecture_id": prefecture_id,
            "prefecture_name": by_id[prefecture_id]["name"] if prefecture_id in by_id else "",
            "routing_confidence": confidence,
            "routing_reason": reason,
            "review_status": "未確認・公開禁止",
            "publication_allowed": False,
        })

        if key not in seen:
            bucket = routed[prefecture_id] if prefecture_id else unclassified
            bucket[key] = record
            seen[key] = {
                "prefecture_id": prefecture_id,
                "record": record,
                "bucket": bucket,
            }
            continue

        previous = seen[key]
        existing = previous["record"]
        sources = list(existing.get("duplicate_source_records", []))
        sources.append({
            "source_name": candidate.get("source_name", ""),
            "intake_file": candidate.get("intake_file", ""),
            "url": url,
        })
        existing["duplicate_source_records"] = sources
        existing["duplicate_count"] = len(sources) + 1

        old_id = previous["prefecture_id"]
        if old_id != prefecture_id:
            # Remove the record from its former bucket and hold the merged
            # evidence in the manual-review queue, including all later matches.
            previous["bucket"].pop(key, None)
            existing["prefecture_id"] = ""
            existing["prefecture_name"] = ""
            existing["routing_confidence"] = "unclassified"
            existing["routing_reason"] = "同一URLの候補で都道府県判定が競合"
            unclassified[key] = existing
            previous["prefecture_id"] = ""
            previous["bucket"] = unclassified
        elif old_id == "":
            # Once a URL has conflicting location evidence, never auto-route it
            # again even if a later duplicate appears to agree with one side.
            existing["routing_reason"] = "同一URLの候補で都道府県判定が競合"
        else:
            existing["routing_reason"] = reason if existing.get("routing_reason") == reason else existing.get("routing_reason")

    return (
        {prefecture_id: list(rows.values()) for prefecture_id, rows in routed.items() if prefecture_id},
        list(unclassified.values()),
    )

def build_outputs(input_paths=DEFAULT_INPUTS, output_dir=DEFAULT_OUTPUT,
                  catalog_path=DEFAULT_CATALOG, config_path=DEFAULT_CONFIG):
    by_id, by_name, municipalities = load_prefecture_index(catalog_path, config_path)
    candidates = read_candidates(input_paths)
    routed, unclassified = route_candidates(candidates, by_id, by_name, municipalities)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        "mode": "national_review_only_routing",
        "source_candidate_count": len(candidates),
        "routed_prefecture_count": len(routed),
        "routed_candidate_count": sum(len(rows) for rows in routed.values()),
        "unclassified_candidate_count": len(unclassified),
        "publication_enabled": False,
        "approval_required": True,
        "prefectures": {},
    }
    for prefecture_id, rows in sorted(routed.items()):
        name = by_id[prefecture_id]["name"]
        payload = {
            "mode": "national_review_only_routing",
            "prefecture_id": prefecture_id,
            "prefecture_name": name,
            "candidate_count": len(rows),
            "review_status": "未確認・公開禁止",
            "publication_allowed": False,
            "candidates": rows,
        }
        (output_dir / f"{prefecture_id}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        summary["prefectures"][prefecture_id] = {
            "name": name, "candidate_count": len(rows)
        }

    (output_dir / "unclassified.json").write_text(
        json.dumps({
            "mode": "national_review_only_routing",
            "review_status": "未確認・公開禁止",
            "publication_allowed": False,
            "candidate_count": len(unclassified),
            "candidates": unclassified,
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (output_dir.parent / "national_routing_report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--inputs", nargs="*", default=[str(path) for path in DEFAULT_INPUTS])
    parser.add_argument("--catalog", default=str(DEFAULT_CATALOG))
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    args = parser.parse_args()
    summary = build_outputs(args.inputs, args.output_dir, args.catalog, args.config)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
