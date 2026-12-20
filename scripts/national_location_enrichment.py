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
    """Extract locations explicitly labelled as a store/site address."""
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
        qualified = []
        for prefecture_id, prefecture_name, municipality in index:
            marker = prefecture_name + municipality
            if marker in tail:
                qualified.append((prefecture_id, marker))
        qualified_ids = {row[0] for row in qualified}
        if len(qualified_ids) == 1:
            prefecture_id, marker = qualified[0]
            location_type = "explicit_store_address"
        elif not qualified_ids:
            bare = [
                (prefecture_ids[0], municipality)
                for municipality, prefecture_ids in municipalities.items()
                if len(prefecture_ids) == 1 and re.search(re.escape(municipality), tail)
            ]
            if len(bare) != 1:
                continue
            prefecture_id, marker = bare[0]
            location_type = "contextual_municipality"
        else:
            continue
        fragment = re.split(r"[。！？!?\n；;]", tail, maxsplit=1)[0].strip(" 、,")
        return {
            "prefecture_id": prefecture_id,
            "address": fragment[:160],
            "evidence": "明示された店舗所在地ラベルと公式市区町村辞書",
            "matched_municipality": marker,
            "location_type": location_type,
        }
    return None


def extract_contextual_store_location(text, by_id, municipalities):
    """Extract municipality-level routing evidence only when tied directly to an opening action."""
    value = _clean(text)
    if not value:
        return None
    index = _municipality_index(by_id, municipalities)
    sentences = re.split(r"(?<=[。！？!?])|[\n]", value)
    excluded_context = re.compile(
        r"本社|本店所在地|本社所在地|本店住所|所在地（本社）|登記|本店を構える|"
        r"運営会社.*(?:住所|所在地)|会社概要|住んでいる|在住|出身|おすすめ"
    )
    opening_action = r"(?:オープン|開店|出店|開業|営業開始|開設|誕生)"
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence or excluded_context.search(sentence):
            continue
        qualified = []
        for prefecture_id, prefecture_name, municipality in index:
            marker = prefecture_name + municipality
            relation = (
                re.escape(municipality)
                + r"(?:内)?(?:に|で|の)?[^。！？!?\n]{0,18}"
                + opening_action
            )
            if marker in sentence and re.search(relation, sentence):
                qualified.append((prefecture_id, marker, municipality))
        qualified_ids = {row[0] for row in qualified}
        if len(qualified_ids) == 1:
            prefecture_id, marker, municipality = qualified[0]
            return {
                "prefecture_id": prefecture_id,
                "address": sentence[:160],
                "evidence": "市区町村名と店舗の開店・出店動作の直接的な文脈一致（住所表記は要確認）",
                "matched_municipality": municipality,
                "location_type": "contextual_municipality",
            }
        if len(qualified_ids) > 1:
            continue
        bare_matches = []
        for municipality, prefecture_ids in municipalities.items():
            if len(prefecture_ids) != 1:
                continue
            relation = (
                re.escape(municipality)
                + r"(?:内)?(?:に|で|の)?[^。！？!?\n]{0,18}"
                + opening_action
            )
            if re.search(relation, sentence):
                bare_matches.append((prefecture_ids[0], municipality))
        if len(bare_matches) == 1:
            prefecture_id, municipality = bare_matches[0]
            return {
                "prefecture_id": prefecture_id,
                "address": sentence[:160],
                "evidence": "一意の公式市区町村名と店舗の開店・出店動作の直接的な文脈一致（県名・番地未確認）",
                "matched_municipality": municipality,
                "location_type": "contextual_municipality",
            }
    return None

def enrich_candidate(candidate, by_id, municipalities):
    """Add routing evidence while preserving verified address semantics."""
    result = dict(candidate)
    existing = _clean(
        result.get("store_address") or result.get("address")
        or result.get("facility_address") or result.get("location")
    )
    if existing:
        return result

    # Keep source fields separate: a store-opening headline must not lend its
    # opening keywords to an unrelated audience sentence mentioning a city.
    text_fields = [
        _clean(result.get(key))
        for key in ("title", "article_body_excerpt", "body_excerpt", "description", "summary")
        if _clean(result.get(key))
    ]
    location = None
    for text in text_fields:
        location = extract_labeled_store_location(text, by_id, municipalities)
        if location:
            break
    if not location:
        for text in text_fields:
            location = extract_contextual_store_location(text, by_id, municipalities)
            if location:
                break
    if location:
        result["location_extraction"] = location
        if location["location_type"] == "explicit_store_address":
            result["store_address"] = location["address"]
            result["address"] = location["address"]
        else:
            result["location_context"] = location["address"]
    return result

