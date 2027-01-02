"""Route raw store-news candidates to a national, review-only inbox."""
import argparse
import json
import re
import unicodedata
from functools import lru_cache
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

try:
    from scripts.store_candidate_splitter import split_multi_store_candidate, build_store_address_index
    from scripts.national_location_enrichment import enrich_candidate
except ImportError:
    from store_candidate_splitter import split_multi_store_candidate, build_store_address_index
    from national_location_enrichment import enrich_candidate

try:
    from scripts.national_store_event_eligibility import annotate_store_event_eligibility
    from scripts.national_publication_gate import annotate_corroboration, annotate_publication_gate
except ImportError:
    from national_store_event_eligibility import annotate_store_event_eligibility
    from national_publication_gate import annotate_corroboration, annotate_publication_gate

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


@lru_cache(maxsize=64)
def _qualified_municipality_pattern(prefecture_name, municipality_names):
    """Compile one longest-first matcher per prefecture/master combination."""
    terms = sorted(set(municipality_names), key=len, reverse=True)
    markers = {prefecture_name + name: name for name in terms}
    if not markers:
        return None, {}
    pattern = re.compile("|".join(re.escape(marker) for marker in
                                  sorted(markers, key=len, reverse=True)))
    return pattern, markers


def municipality_matches(text, prefecture_name, municipality_names):
    """Match official prefecture/municipality pairs with one compiled scan."""
    normalized = clean(text)
    pattern, markers = _qualified_municipality_pattern(
        prefecture_name, tuple(sorted(set(municipality_names)))
    )
    if not pattern:
        return []
    return [markers[match.group(0)] for match in pattern.finditer(normalized)]


def title_store_municipality_matches(title, prefecture_name, municipality_names):
    """Allow a city-name stem only in a prefecture-qualified store title.

    Example: 群馬県初出店・高崎店 -> 高崎市. This is routing evidence only,
    never a verified street address. Town/village/ward abbreviations are excluded.
    """
    normalized = clean(title)
    matches = municipality_matches(normalized, prefecture_name, municipality_names)
    if matches or prefecture_name not in normalized:
        return matches
    inferred = []
    for name in municipality_names:
        if not name.endswith("市"):
            continue
        stem = name[:-1]
        if re.search(re.escape(stem) + r"(?:駅前)?店", normalized):
            inferred.append(name)
    return inferred if len(inferred) == 1 else []


def source_area_prefecture(candidate, by_id, by_name, municipalities):
    """Resolve only an explicitly configured, non-national feed coverage area."""
    raw_area = candidate.get("area")
    if isinstance(raw_area, str):
        areas = [clean(raw_area)]
    elif isinstance(raw_area, list):
        areas = [clean(value) for value in raw_area if clean(value)]
    else:
        areas = []
    if not areas:
        return ""

    resolved_ids = set()
    for area in areas:
        if area in {"全国", "全国対象", "日本全国"} or "全国" in area:
            return ""
        normalized = area.replace("内", "").strip()
        prefecture_id = by_name.get(normalized)
        if prefecture_id:
            resolved_ids.add(prefecture_id)
            continue
        municipality_ids = set(municipalities.get(normalized, []))
        if len(municipality_ids) == 1:
            resolved_ids.update(municipality_ids)
            continue
        for prefecture_name, candidate_id in by_name.items():
            if normalized == prefecture_name or area == prefecture_name + "内":
                resolved_ids.add(candidate_id)
                break

    return next(iter(resolved_ids)) if len(resolved_ids) == 1 else ""


def classify_location(candidate, by_id, by_name, municipalities, names_by_prefecture=None):
    """Route from exact prefecture + official municipality pairs only."""
    title = clean(candidate.get("title"))
    body = " ".join(
        clean(candidate.get(key))
        for key in ("article_body_excerpt", "body_excerpt", "description", "summary")
        if clean(candidate.get(key))
    )
    if names_by_prefecture is None:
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

    title_matches = []
    for prefecture_id, prefecture in by_id.items():
        for name in title_store_municipality_matches(
            title, prefecture["name"], names_by_prefecture.get(prefecture_id, [])
        ):
            title_matches.append((prefecture_id, name))
    title_ids = sorted({item[0] for item in title_matches})
    if len(title_ids) == 1:
        prefecture_id = title_ids[0]
        evidence = next(item for item in title_matches if item[0] == prefecture_id)
        exact = evidence[1] in municipality_matches(
            title, by_id[prefecture_id]["name"],
            names_by_prefecture.get(prefecture_id, [])
        )
        if exact:
            return prefecture_id, "high", f"見出しに{evidence[1]}を公式市区町村辞書で確認"
        return prefecture_id, "medium", (
            f"県名付き店舗見出しの市名略記から{evidence[1]}を推定（番地未確認）"
        )
    if len(title_ids) > 1:
        return "", "unclassified", "見出しに複数都道府県の所在地候補"

    body_matches = []
    for prefecture_id, prefecture in by_id.items():
        label_pattern = r"(?<!本社)(?:店舗所在地|店舗住所|出店場所|所在地|住所|アクセス)\s*(?:は|：|:)?\s*"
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
    pair_matches = []
    # A head-office address is not the store address.
    pair_body = re.sub(r"[^。]*本社[^。]*。", "", body)
    for prefecture_id, prefecture in by_id.items():
        for name in municipality_matches(pair_body, prefecture["name"],
                                         names_by_prefecture.get(prefecture_id, [])):
            pair_matches.append((prefecture_id, name))
    pair_ids = sorted({item[0] for item in pair_matches})
    if len(pair_ids) == 1 and len({item[1] for item in pair_matches}) == 1:
        prefecture_id, name = pair_matches[0]
        return prefecture_id, "high", f"本文に{by_id[prefecture_id]['name']}{name}を公式市区町村辞書で確認"
    # Trust internally extracted municipality evidence only after re-validating
    # the prefecture/municipality pair against the official master.
    extraction = candidate.get("location_extraction")
    if isinstance(extraction, dict) and extraction.get("location_type") == "contextual_municipality":
        extracted_prefecture_id = clean(extraction.get("prefecture_id"))
        extracted_municipality = clean(extraction.get("matched_municipality"))
        if (
            extracted_prefecture_id in by_id
            and extracted_municipality
            and extracted_prefecture_id in municipalities.get(extracted_municipality, [])
        ):
            return extracted_prefecture_id, "medium", (
                f"店舗関連文脈に{extracted_municipality}を確認"
                "（公式市区町村辞書で県を照合、番地未確認）"
            )
    contextual_values = [clean(candidate.get("location_context"))]
    contextual_matches = []
    for context in contextual_values:
        if not context:
            continue
        for prefecture_id, prefecture in by_id.items():
            for name in municipality_matches(context, prefecture["name"],
                                             names_by_prefecture.get(prefecture_id, [])):
                contextual_matches.append((prefecture_id, name))
    contextual_ids = sorted({item[0] for item in contextual_matches})
    if len(contextual_ids) == 1:
        prefecture_id = contextual_ids[0]
        evidence = next(item for item in contextual_matches if item[0] == prefecture_id)
        return prefecture_id, "medium", (
            f"店舗関連文脈に{evidence[1]}を確認（番地を含む店舗住所は未確認）"
        )
    if len(contextual_ids) > 1:
        return "", "unclassified", "店舗関連文脈に複数都道府県の候補"

    # Use feed coverage only as a last-resort prefecture-level hint. Never use
    # nationwide feeds, and never override explicit article location evidence.
    source_prefecture_id = source_area_prefecture(
        candidate, by_id, by_name, municipalities
    )
    if source_prefecture_id:
        mentioned_other_prefectures = {
            prefecture_id for prefecture_id, prefecture in by_id.items()
            if prefecture_id != source_prefecture_id
            and prefecture["name"] in (title + " " + body)
        }
        if not mentioned_other_prefectures:
            source_name = clean(candidate.get("source_name")) or "地域限定情報源"
            return source_prefecture_id, "low", (
                f"情報源の対象地域（{source_name}）から"
                f"{by_id[source_prefecture_id]['name']}に振り分け"
                "（市区町村・店舗住所は未確認）"
            )
        return "", "unclassified", "情報源の対象地域と記事内の別都道府県情報が競合"

    return "", "unclassified", "店舗住所として都道府県と公式市区町村名を確認できない"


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


def classify_unclassified_diagnostic(candidate, by_id, municipalities):
    """Explain missing routing evidence without changing routing eligibility."""
    title = clean(candidate.get("title"))
    body = " ".join(clean(candidate.get(key)) for key in
                    ("article_body_excerpt", "body_excerpt", "description", "summary")
                    if clean(candidate.get(key)))
    method = clean(candidate.get("body_excerpt_method"))
    page_status = clean(candidate.get("article_fetch_status"))
    combined = title + " " + body
    raw_area = candidate.get("area")
    area_values = [clean(raw_area)] if isinstance(raw_area, str) else (
        [clean(value) for value in raw_area if clean(value)]
        if isinstance(raw_area, list) else []
    )
    if area_values and any("全国" not in value for value in area_values):
        if method == "not_fetched_limit":
            return "regional_source_area_hint_available_article_not_fetched"
        return "regional_source_area_hint_available_but_not_routed"
    if method == "not_fetched_limit":
        return "article_page_not_fetched_request_cap"
    if "Google ニュースが世界中のニュース提供元" in body:
        return "google_news_wrapper_text_only"
    if page_status.startswith("http_") or page_status in {
        "timeout", "connection_error", "request_error", "parse_error"
    }:
        return "article_page_fetch_failed"
    if re.search(r"本社|本店所在地|本社所在地|会社概要", combined) and not re.search(
        r"店舗所在地|店舗住所|出店場所|新店舗所在地|新店舗住所", combined
    ):
        return "corporate_or_hq_context_only"
    prefecture_mentions = [
        item["name"] for item in by_id.values() if item["name"] in combined
    ]
    municipality_mentions = [
        name for name in municipalities if name in combined
    ]
    if prefecture_mentions and not municipality_mentions:
        return "prefecture_mentioned_municipality_missing"
    if municipality_mentions and not prefecture_mentions:
        return "municipality_mentioned_without_prefecture"
    if prefecture_mentions and municipality_mentions:
        return "prefecture_municipality_not_linked_or_ambiguous"
    return "no_prefecture_municipality_evidence"


def route_candidates(candidates, by_id, by_name, municipalities):
    routed, unclassified, seen = defaultdict(dict), {}, {}
    # Build the prefecture -> municipality index once per run, not once per
    # candidate. The previous per-candidate rebuild scanned the full 1,700+
    # municipality master 47 times for every candidate.
    names_by_prefecture = {
        prefecture_id: [name for name, ids in municipalities.items() if prefecture_id in ids]
        for prefecture_id in by_id
    }
    municipality_index = None
    try:
        from scripts.national_location_enrichment import build_municipality_index
    except ImportError:
        from national_location_enrichment import build_municipality_index
    municipality_index = build_municipality_index(by_id, municipalities)

    address_index = build_store_address_index(by_id, municipalities)
    expanded_candidates = []
    for candidate_number, candidate in enumerate(candidates, start=1):
        enriched = enrich_candidate(candidate, by_id, municipalities, municipality_index=municipality_index)
        expanded_candidates.extend(
            split_multi_store_candidate(enriched, by_id, municipalities, address_index=address_index)
        )
        if candidate_number % 100 == 0:
            print(f"ROUTING PROGRESS | enriched={candidate_number}/{len(candidates)}")

    for candidate_number, candidate in enumerate(expanded_candidates, start=1):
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
        prefecture_id, confidence, reason = classify_location(
            candidate, by_id, by_name, municipalities,
            names_by_prefecture=names_by_prefecture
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
    raw_candidates = read_candidates(input_paths)
    classified_candidates = [annotate_store_event_eligibility(row) for row in raw_candidates]
    excluded = []
    candidates = []
    eligibility_counts = defaultdict(int)
    eligibility_reason_counts = defaultdict(int)
    for row in classified_candidates:
        status = clean(row.get("store_event_eligibility")) or "review_required"
        reason = clean(row.get("store_event_eligibility_reason")) or "eligibility_reason_missing"
        eligibility_counts[status] += 1
        eligibility_reason_counts[reason] += 1
        if status == "excluded":
            rejected = dict(row)
            rejected["review_status"] = "除外・公開禁止"
            rejected["publication_allowed"] = False
            excluded.append(rejected)
        else:
            candidates.append(row)

    routed, unclassified = route_candidates(candidates, by_id, by_name, municipalities)
    # Shared six-item gate for every prefecture. Discovery stays review-only;
    # auto_publish_ready is a label for the publication pipeline, not permission.
    names_by_prefecture = {
        prefecture_id: [name for name, ids in municipalities.items() if prefecture_id in ids]
        for prefecture_id in by_id
    }
    for prefecture_id, rows in routed.items():
        routed[prefecture_id] = annotate_corroboration([
            annotate_publication_gate(row, names_by_prefecture.get(prefecture_id, []))
            for row in rows
        ])
    unclassified = [annotate_publication_gate(row, []) for row in unclassified]
    excluded = [annotate_publication_gate(row, []) for row in excluded]
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    reason_counts = defaultdict(int)
    diagnostic_counts = defaultdict(int)
    for row in unclassified:
        reason_counts[clean(row.get("routing_reason")) or "理由不明"] += 1
        diagnostic = classify_unclassified_diagnostic(row, by_id, municipalities)
        row["routing_diagnostic"] = diagnostic
        diagnostic_counts[diagnostic] += 1
    decision_counts = defaultdict(int)
    decision_reason_counts = defaultdict(int)
    industry_counts = defaultdict(int)
    all_records = [row for rows in routed.values() for row in rows] + unclassified + excluded
    for row in all_records:
        decision_counts[clean(row.get("publication_decision")) or "hold"] += 1
        industry_counts[clean(row.get("industry")) or "その他店舗"] += 1
        for reason in row.get("publication_gate_reasons", []):
            decision_reason_counts[clean(reason)] += 1
    summary = {"mode": "national_review_only_routing", "source_candidate_count": len(raw_candidates),
               "publication_decision_counts": dict(sorted(decision_counts.items())),
               "corroborated_duplicate_count": sum(
                   1 for row in all_records if row.get("corroborated_duplicate")),
               "publication_gate_reason_counts": dict(sorted(
                   decision_reason_counts.items(), key=lambda item: (-item[1], item[0]))),
               "industry_counts": dict(sorted(
                   industry_counts.items(), key=lambda item: (-item[1], item[0]))),
               "eligibility_counts": dict(sorted(eligibility_counts.items())),
               "eligibility_reason_counts": dict(sorted(eligibility_reason_counts.items())),
               "excluded_candidate_count": len(excluded),
               "routed_input_candidate_count": len(candidates),
               "routed_prefecture_count": len(routed),
               "routed_candidate_count": sum(len(rows) for rows in routed.values()),
               "unclassified_candidate_count": len(unclassified),
               "publication_enabled": False, "approval_required": True, "prefectures": {},
               "unclassified_reason_counts": dict(sorted(reason_counts.items(),
                                                          key=lambda item: (-item[1], item[0]))),
               "unclassified_diagnostic_counts": dict(sorted(
                   diagnostic_counts.items(), key=lambda item: (-item[1], item[0])
               ))} 
    for prefecture_id, rows in sorted(routed.items()):
        name = by_id[prefecture_id]["name"]
        payload = {"mode": "national_review_only_routing", "prefecture_id": prefecture_id,
                   "prefecture_name": name, "candidate_count": len(rows),
                   "review_status": "未確認・公開禁止", "publication_allowed": False,
                   "candidates": rows}
        (output_dir / f"{prefecture_id}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        prefecture_decisions = defaultdict(int)
        prefecture_industries = defaultdict(int)
        for row in rows:
            prefecture_decisions[clean(row.get("publication_decision")) or "hold"] += 1
            prefecture_industries[clean(row.get("industry")) or "その他店舗"] += 1
        summary["prefectures"][prefecture_id] = {
            "name": name, "candidate_count": len(rows),
            "publication_decision_counts": dict(sorted(prefecture_decisions.items())),
            "industry_counts": dict(sorted(prefecture_industries.items())),
        }
    (output_dir / "unclassified.json").write_text(json.dumps({
        "mode": "national_review_only_routing", "review_status": "未確認・公開禁止",
        "publication_allowed": False, "candidate_count": len(unclassified),
        "candidates": unclassified}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "excluded.json").write_text(json.dumps({
        "mode": "national_review_only_routing", "review_status": "除外・公開禁止",
        "publication_allowed": False, "candidate_count": len(excluded),
        "candidates": excluded}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
