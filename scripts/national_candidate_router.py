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
    """Route only when an address-like signal identifies one prefecture.

    Publisher/feed areas and general narrative mentions are never treated as
    store locations. A prefecture name alone or municipality-only mention is
    insufficient: ambiguous candidates remain in the manual-review queue.
    """
    title = clean(candidate.get("title"))
    body = clean(
        candidate.get("body_excerpt")
        or candidate.get("description")
        or candidate.get("summary")
    )

    # Structured address fields are the strongest evidence. Require both the
    # prefecture and a configured municipality in the same address value.
    address_values = [
        clean(candidate.get(key))
        for key in ("store_address", "address", "facility_address", "location")
        if clean(candidate.get(key))
    ]
    address_matches = []
    for address in address_values:
        for name, prefecture_id in by_name.items():
            towns = municipalities
            matching_towns = [
                town for town, ids in towns.items()
                if prefecture_id in ids and town in address
            ]
            if name in address and matching_towns:
                address_matches.append((prefecture_id, name, matching_towns[0], address))
    unique_address_ids = sorted({item[0] for item in address_matches})
    if len(unique_address_ids) == 1:
        prefecture_id = unique_address_ids[0]
        evidence = next(item for item in address_matches if item[0] == prefecture_id)
        return prefecture_id, "high", (
            f"住所欄に{evidence[1]}{evidence[2]}を確認"
        )
    if len(unique_address_ids) > 1:
        return "", "unclassified", "住所欄に複数都道府県の所在地候補"

    # A title can be used only when it explicitly pairs a prefecture with one
    # of its configured municipalities (e.g. 【島根県松江市】). A prefecture
    # name by itself is not enough to distinguish a store from a head office.
    title_matches = []
    for name, prefecture_id in by_name.items():
        if name not in title:
            continue
        matching_towns = [
            town for town, ids in municipalities.items()
            if prefecture_id in ids and town in title
        ]
        if matching_towns:
            title_matches.append((prefecture_id, name, matching_towns[0]))
    title_ids = sorted({item[0] for item in title_matches})
    if len(title_ids) == 1:
        prefecture_id = title_ids[0]
        evidence = next(item for item in title_matches if item[0] == prefecture_id)
        return prefecture_id, "high", f"見出しに{evidence[1]}{evidence[2]}を明記"
    if len(title_ids) > 1:
        return "", "unclassified", "見出しに複数都道府県の所在地候補"

    # Body text is accepted only when a location label ("所在地"/"住所")
    # directly introduces a full prefecture + municipality expression.
    body_matches = []
    for name, prefecture_id in by_name.items():
        towns = [
            town for town, ids in municipalities.items()
            if prefecture_id in ids
        ]
        for town in towns:
            pattern = (
                r"(?:所在地|住所|店舗所在地|店舗住所|出店場所)\\s*(?:は|：|:)?\\s*"
                + re.escape(name) + r"\\s*" + re.escape(town)
            )
            if re.search(pattern, body):
                body_matches.append((prefecture_id, name, town))
    body_ids = sorted({item[0] for item in body_matches})
    if len(body_ids) == 1:
        prefecture_id = body_ids[0]
        evidence = next(item for item in body_matches if item[0] == prefecture_id)
        return prefecture_id, "high", f"本文の所在地欄に{evidence[1]}{evidence[2]}を明記"
    if len(body_ids) > 1:
        return "", "unclassified", "本文の所在地欄に複数都道府県の候補"

    return "", "unclassified", "店舗住所として都道府県と市町村を確認できない"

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
