"""Conservative location extraction for nationwide store-news candidates."""
import re
import unicodedata


def _clean(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or ""))).strip()


def _municipality_index(by_id, municipalities):
    result = []
    for name, prefecture_ids in municipalities.items():
        for prefecture_id in prefecture_ids:
            prefecture = by_id.get(prefecture_id, {})
            result.append((prefecture_id, prefecture.get("name", ""), name))
    return result


def extract_labeled_store_location(text, by_id, municipalities):
    """Extract only locations explicitly labelled as a store/site address."""
    value = _clean(text)
    if not value:
        return None
    label = re.compile(
        r"(?:店舗所在地|店舗住所|出店場所|新店舗所在地|新店舗住所)"
        r"\s*(?:は|：|:)?\s*"
    )
    index = _municipality_index(by_id, municipalities)
    for match in label.finditer(value):
        tail = value[match.end():match.end() + 180]
        found = []
        for prefecture_id, prefecture_name, municipality in index:
            marker = prefecture_name + municipality
            if marker in tail:
                found.append((prefecture_id, marker, tail))
        prefecture_ids = {row[0] for row in found}
        if len(prefecture_ids) == 1:
            prefecture_id, marker, tail = next(row for row in found if row[0] in prefecture_ids)
            # Keep a compact address fragment; never infer street numbers.
            fragment = re.split(r"[。！？!?\n；;]", tail, maxsplit=1)[0].strip(" 、,")
            return {
                "prefecture_id": prefecture_id,
                "address": fragment[:160],
                "evidence": "明示された店舗所在地ラベルと公式市区町村辞書",
                "matched_municipality": marker,
            }
    return None


def enrich_candidate(candidate, by_id, municipalities):
    """Add a high-confidence store address only from explicitly labelled text."""
    result = dict(candidate)
    existing = _clean(
        result.get("store_address") or result.get("address")
        or result.get("facility_address") or result.get("location")
    )
    if existing:
        return result
    # Preserve and inspect both the RSS description and the separately fetched
    # article-page excerpt. The latter may contain the explicit store address
    # omitted from an RSS summary.
    text = " ".join(
        _clean(result.get(key))
        for key in ("article_body_excerpt", "body_excerpt", "description", "summary")
        if _clean(result.get(key))
    )
    location = extract_labeled_store_location(text, by_id, municipalities)
    if location:
        result["store_address"] = location["address"]
        result["address"] = location["address"]
        result["location_extraction"] = location
    return result
