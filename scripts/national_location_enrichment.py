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
        elif not qualified_ids:
            bare = [
                (prefecture_ids[0], municipality)
                for municipality, prefecture_ids in municipalities.items()
                if len(prefecture_ids) == 1 and re.search(re.escape(municipality), tail)
            ]
            if len(bare) != 1:
                continue
            prefecture_id, marker = bare[0]
        else:
            continue
        fragment = re.split(r"[。！？!?\n；;]", tail, maxsplit=1)[0].strip(" 、,")
        return {
            "prefecture_id": prefecture_id,
            "address": fragment[:160],
            "evidence": "明示された店舗所在地ラベルと公式市区町村辞書",
            "matched_municipality": marker,
            "location_type": "contextual_municipality",
        }
    return None


def extract_contextual_store_location(text, by_id, municipalities):
    """Extract municipality-level routing evidence from clear store-opening context.

    A bare municipality name is accepted only when the official master maps that
    exact name to one prefecture. This is routing evidence, never a street address.
    """
    value = _clean(text)
    if not value:
        return None
    index = _municipality_index(by_id, municipalities)
    sentences = re.split(r"(?<=[。！？!?])|[\n]", value)
    excluded_context = re.compile(
        r"本社|本店所在地|本社所在地|本店住所|所在地（本社）|登記|本店を構える|"
        r"運営会社.*(?:住所|所在地)|会社概要"
    )
    store_context = re.compile(
        r"店舗|新店|新店舗|支店|営業所|テナント|ショップ|カフェ|飲食店|"
        r"出店|開店|開業|オープン|営業開始"
    )
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence or excluded_context.search(sentence):
            continue
        if not store_context.search(sentence):
            continue

        qualified = []
        for prefecture_id, prefecture_name, municipality in index:
            marker = prefecture_name + municipality
            if marker in sentence:
                qualified.append((prefecture_id, marker))
        qualified_ids = {row[0] for row in qualified}
        if len(qualified_ids) == 1:
            prefecture_id, marker = qualified[0]
            return {
                "prefecture_id": prefecture_id,
                "address": sentence[:160],
                "evidence": "店舗・出店関連文脈と公式市区町村辞書の一致（住所表記は要確認）",
                "matched_municipality": marker,
                "location_type": "contextual_municipality",
            }
        if len(qualified_ids) > 1:
            continue

        bare_matches = []
        for municipality, prefecture_ids in municipalities.items():
            if len(prefecture_ids) != 1:
                continue
            if re.search(re.escape(municipality), sentence):
                bare_matches.append((prefecture_ids[0], municipality))
        bare_ids = {row[0] for row in bare_matches}
        if len(bare_ids) == 1 and len(bare_matches) == 1:
            prefecture_id, municipality = bare_matches[0]
            return {
                "prefecture_id": prefecture_id,
                "address": sentence[:160],
                "evidence": "店舗・出店関連文脈と一意に対応する公式市区町村名（県名・番地未確認）",
                "matched_municipality": municipality,
                "location_type": "contextual_municipality",
            }
    return None


def enrich_candidate(candidate, by_id, municipalities):
    """Add routing evidence without presenting municipality-only text as a street address."""
    result = dict(candidate)
    existing = _clean(
        result.get("store_address") or result.get("address")
        or result.get("facility_address") or result.get("location")
    )
    if existing:
        return result
    text = " ".join(
        _clean(result.get(key))
        for key in ("article_body_excerpt", "body_excerpt", "description", "summary")
        if _clean(result.get(key))
    )
    location = extract_labeled_store_location(text, by_id, municipalities)
    if not location:
        location = extract_contextual_store_location(text, by_id, municipalities)
    if location:
        result["location_extraction"] = location
        result["location_context"] = location["address"]
    return result
