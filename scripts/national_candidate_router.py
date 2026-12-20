"""Route raw store-news candidates to a national, review-only inbox."""
import argparse
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

try:
    from scripts.store_candidate_splitter import split_multi_store_candidate
    from scripts.national_location_enrichment import enrich_candidate
except ImportError:
    from store_candidate_splitter import split_multi_store_candidate
    from national_location_enrichment import enrich_candidate

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = ROOT / "data" / "prefecture_catalog.json"
DEFAULT_CONFIG = ROOT / "data" / "prefecture_config.json"
DEFAULT_MASTER = ROOT / "data" / "municipality_master.json"
DEFAULT_INPUTS = [ROOT / "data" / "source_checks.json", ROOT / "data" / "rss_candidates.json"]
DEFAULT_OUTPUT = ROOT / "data" / "national_inbox"


def load_json(path, fallback=None):
    path = Path(path)
    if not path.exists():
        return fallback
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def clean(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or ""))).strip()


def normalize_url(value):
    try:
        parsed = urlsplit(clean(value))
        if not parsed.scheme or not parsed.netloc:
            return clean(value)
        query = [(key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True)
                 if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid", "yclid"}]
        return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(),
                           parsed.path.rstrip("/") or "/", urlencode(query), ""))
    except (TypeError, ValueError):
        return clean(value)


def load_prefecture_index(catalog_path=DEFAULT_CATALOG, config_path=DEFAULT_CONFIG,
                          master_path=DEFAULT_MASTER):
    catalog = load_json(catalog_path, {})
    config = load_json(config_path, {})
    by_id, by_name = {}, {}
    for item in catalog.get("prefectures", []):
        prefecture_id, name = clean(item.get("id")), clean(item.get("name"))
        if prefecture_id and name:
            by_id[prefecture_id] = {"id": prefecture_id, "name": name, "code": clean(item.get("code"))}
            by_name[name] = prefecture_id

    municipalities = defaultdict(list)
    master = load_json(master_path, {}) if master_path else {}
    records = master.get("records", []) if isinstance(master, dict) else []
    if records:
        if master.get("prefecture_count", 0) < 47 or len(records) < 1700:
            raise ValueError("municipality master is incomplete; refusing heuristic fallback")
        for record in records:
            prefecture_id = by_name.get(clean(record.get("prefecture_name")))
            name = clean(record.get("name") or record.get("municipality_name"))
            if prefecture_id and name and prefecture_id not in municipalities[name]:
                municipalities[name].append(prefecture_id)
    else:
        # Compatibility fallback for local test fixtures and older deployments.
        for prefecture_id, item in config.get("prefectures", {}).items():
            for town in item.get("municipalities", []):
                town = clean(town)
                if town and prefecture_id not in municipalities[town]:
                    municipalities[town].append(prefecture_id)
    return by_id, by_name, municipalities


def municipality_matches(text, prefecture_name, municipality_names):
    """Match only an exact official municipality name after its prefecture."""
    normalized = clean(text)
    return [name for name in municipality_names
            if (prefecture_name + name) in normalized]


def classify_location(candidate, by_id, by_name, municipalities):
    """Route from exact prefecture + official municipality pairs only."""
    title = clean(candidate.get("title"))
    body = " ".join(
        clean(candidate.get(key))
        for key in ("article_body_excerpt", "body_excerpt", "description", "summary")
        if clean(candidate.get(key))
    )
    names_by_prefecture = {
        prefecture_id: [name for name, ids in municipalities.items() if prefecture_id in ids]
        for prefecture_id in by_id
    }

    address_values = [clean(candidate.get(key)) for key in
                      ("store_address", "address", "facility_address", "location")
                      if clean(candidate.get(key))]
    address_matches = []
    for address in address_values:
        for prefecture_id, prefecture in by_id.items():
            for name in municipality_matches(address, prefecture["name"],
                                             names_by_prefecture.get(prefecture_id, [])):
                address_matches.append((prefecture_id, name, address))
    address_ids = sorted({item[0] for item in address_matches})
    if len(address_ids) == 1:
        prefecture_id = address_ids[0]
        evidence = next(item for item in address_matches if item[0] == prefecture_id)
        return prefecture_id, "high", f"住所欄に{evidence[1]}を公式市区町村辞書で確認"
    if len(address_ids) > 1:
        return "", "unclassified", "住所欄に複数都道府県の所在地候補"

    # Contextual municipality evidence is sufficient for prefecture inbox routing,
    # but is deliberately not represented as a street address and remains review-only.
    location_extraction = candidate.get("location_extraction", {})
    if isinstance(location_extraction, dict) and location_extraction.get("location_type") == "contextual_municipality":
        contextual_prefecture = clean(location_extraction.get("prefecture_id"))
        contextual_municipality = clean(location_extraction.get("matched_municipality"))
        if contextual_prefecture in by_id and contextual_municipality:
            expected = by_id[contextual_prefecture]["name"]
            if contextual_municipality.startswith(expected) and contextual_municipality[len(expected):] in names_by_prefecture.get(contextual_prefecture, []):
                return contextual_prefecture, "medium", f"開店文脈に{contextual_municipality}を確認（番地未確認・要審査）"

    title_matches = []
    for prefecture_id, prefecture in by_id.items():
        for name in municipality_matches(title, prefecture["name"],
                                         names_by_prefecture.get(prefecture_id, [])):
            title_matches.append((prefecture_id, name))
    title_ids = sorted({item[0] for item in title_matches})
    if len(title_ids) == 1:
        prefecture_id = title_ids[0]
        evidence = next(item for item in title_matches if item[0] == prefecture_id)
        return prefecture_id, "high", f"見出しに{evidence[1]}を公式市区町村辞書で確認"
    if len(title_ids) > 1:
        return "", "unclassified", "見出しに複数都道府県の所在地候補"

    body_matches = []
    for prefecture_id, prefecture in by_id.items():
        label_pattern = r"(?:店舗所在地|店舗住所|出店場所)\s*(?:は|：|:)?\s*"
        labeled = re.search(label_pattern + r"(.{0,120})", body)
        if not labeled:
            continue
        for name in municipality_matches(labeled.group(1), prefecture["name"],
                                         names_by_prefecture.get(prefecture_id, [])):
            body_matches.append((prefecture_id, name))
    body_ids = sorted({item[0] for item in body_matches})
    if len(body_ids) == 1:
        prefecture_id = body_ids[0]
        evidence = next(item for item in body_matches if item[0] == prefecture_id)
        return prefecture_id, "high", f"本文の店舗所在地欄に{evidence[1]}を公式市区町村辞書で確認"
    if len(body_ids) > 1:
        return "", "unclassified", "本文の店舗所在地欄に複数都道府県の候補"

    # More useful failure diagnostics without weakening the routing threshold.
    evidence_text = " ".join([title, body, *address_values])
    mentioned_prefectures = [
        item["name"] for item in by_id.values() if item["name"] in evidence_text
    ]
    mentioned_municipalities = [
        name for name in municipalities if name and name in evidence_text
    ]
    if len(mentioned_prefectures) > 1:
        return "", "unclassified", "本文等に複数都道府県名があり所在地を特定できない"
    if mentioned_prefectures:
        return "", "unclassified", "都道府県名はあるが対応する公式市区町村名を確認できない"
    if mentioned_municipalities:
        return "", "unclassified", "市区町村名はあるが都道府県名との組合せを確認できない"
    return "", "unclassified", "店舗所在地を示す都道府県・市区町村情報が見つからない"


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
    routed, unclassified, seen = defaultdict(dict), {}, {}
    expanded_candidates = []
    for candidate in candidates:
        enriched = enrich_candidate(candidate, by_id, municipalities)
        expanded_candidates.extend(
            split_multi_store_candidate(enriched, by_id, municipalities)
        )
    for candidate in expanded_candidates:
        url, title = clean(candidate.get("url")), clean(candidate.get("title"))
        if not url or not title:
            continue
        key = normalize_url(url) or f"title:{title}"
        if candidate.get("store_split_key"):
            store_identity = "|".join((
                clean(candidate.get("store_name")),
                clean(candidate.get("store_address") or candidate.get("address")),
                clean(candidate.get("store_split_key")),
            ))
            key = key + "::store::" + store_identity
        prefecture_id, confidence, reason = classify_location(candidate, by_id, by_name, municipalities)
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
            seen[key] = {"prefecture_id": prefecture_id, "record": record, "bucket": bucket}
            continue
        previous, existing = seen[key], seen[key]["record"]
        sources = list(existing.get("duplicate_source_records", []))
        sources.append({"source_name": candidate.get("source_name", ""),
                        "intake_file": candidate.get("intake_file", ""), "url": url})
        existing["duplicate_source_records"] = sources
        existing["duplicate_count"] = len(sources) + 1
        old_id = previous["prefecture_id"]
        if old_id != prefecture_id:
            previous["bucket"].pop(key, None)
            existing.update({"prefecture_id": "", "prefecture_name": "",
                             "routing_confidence": "unclassified",
                             "routing_reason": "同一URLの候補で都道府県判定が競合"})
            unclassified[key] = existing
            previous.update({"prefecture_id": "", "bucket": unclassified})
        elif old_id == "":
            existing["routing_reason"] = "同一URLの候補で都道府県判定が競合"
    return ({prefecture_id: list(rows.values()) for prefecture_id, rows in routed.items() if prefecture_id},
            list(unclassified.values()))


def build_outputs(input_paths=DEFAULT_INPUTS, output_dir=DEFAULT_OUTPUT,
                  catalog_path=DEFAULT_CATALOG, config_path=DEFAULT_CONFIG,
                  master_path=DEFAULT_MASTER):
    by_id, by_name, municipalities = load_prefecture_index(catalog_path, config_path, master_path)
    candidates = read_candidates(input_paths)
    routed, unclassified = route_candidates(candidates, by_id, by_name, municipalities)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    reason_counts = defaultdict(int)
    for row in unclassified:
        reason_counts[clean(row.get("routing_reason")) or "理由不明"] += 1
    summary = {"mode": "national_review_only_routing", "source_candidate_count": len(candidates),
               "routed_prefecture_count": len(routed),
               "routed_candidate_count": sum(len(rows) for rows in routed.values()),
               "unclassified_candidate_count": len(unclassified),
               "publication_enabled": False, "approval_required": True, "prefectures": {},
               "unclassified_reason_counts": dict(sorted(reason_counts.items(),
                                                          key=lambda item: (-item[1], item[0])))} 
    for prefecture_id, rows in sorted(routed.items()):
        name = by_id[prefecture_id]["name"]
        payload = {"mode": "national_review_only_routing", "prefecture_id": prefecture_id,
                   "prefecture_name": name, "candidate_count": len(rows),
                   "review_status": "未確認・公開禁止", "publication_allowed": False,
                   "candidates": rows}
        (output_dir / f"{prefecture_id}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary["prefectures"][prefecture_id] = {"name": name, "candidate_count": len(rows)}
    (output_dir / "unclassified.json").write_text(json.dumps({
        "mode": "national_review_only_routing", "review_status": "未確認・公開禁止",
        "publication_allowed": False, "candidate_count": len(unclassified),
        "candidates": unclassified}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir.parent / "national_routing_report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--inputs", nargs="*", default=None)
    parser.add_argument("--catalog", default=str(DEFAULT_CATALOG))
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--master", default=str(DEFAULT_MASTER))
    args = parser.parse_args()
    if args.inputs is None:
        try:
            from scripts.prefecture_runtime import get_data_file
        except ImportError:
            from prefecture_runtime import get_data_file
        inputs = [get_data_file("source_checks.json"), get_data_file("rss_candidates.json")]
    else:
        inputs = args.inputs
    summary = build_outputs(inputs, args.output_dir, args.catalog, args.config, args.master)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
