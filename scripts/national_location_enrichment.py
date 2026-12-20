"""Conservative location extraction for nationwide store-news candidates."""
import re
import unicodedata


def _clean(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or ""))).strip()


def _compile_pattern(terms):
    unique = sorted(set(term for term in terms if term), key=len, reverse=True)
    return re.compile("|".join(re.escape(term) for term in unique)) if unique else None


def _municipality_index(by_id, municipalities):
    qualified_map, bare_map = {}, {}
    for name, prefecture_ids in municipalities.items():
        for prefecture_id in prefecture_ids:
            prefecture_name = by_id.get(prefecture_id, {}).get("name", "")
            if not prefecture_name or not name:
                continue
            qualified_map.setdefault(prefecture_name + name, []).append(
                (prefecture_id, prefecture_name + name, name)
            )
            if len(prefecture_ids) == 1:
                bare_map.setdefault(name, []).append((prefecture_id, name))
    return {
        "qualified_pattern": _compile_pattern(qualified_map),
        "qualified_map": qualified_map,
        "bare_pattern": _compile_pattern(bare_map),
        "bare_map": bare_map,
    }


def build_municipality_index(by_id, municipalities):
    """Build compiled official-name matchers once for a complete routing run."""
    return _municipality_index(by_id, municipalities)


def _get_index(index, by_id, municipalities):
    return index if isinstance(index, dict) and "qualified_map" in index else _municipality_index(by_id, municipalities)


def extract_labeled_store_location(text, by_id, municipalities, index=None):
    """Extract locations explicitly labelled as a store/site address."""
    value = _clean(text)
    if not value:
        return None
    label = re.compile(
        r"(?:店舗所在地|店舗住所|出店場所|新店舗所在地|新店舗住所)"
        r"\s*(?:は|：|:)?\s*"
    )
    lookup = _get_index(index, by_id, municipalities)
    for match in label.finditer(value):
        tail = value[match.end():match.end() + 180]
        qualified = []
        pattern = lookup["qualified_pattern"]
        if pattern:
            for found in pattern.finditer(tail):
                qualified.extend(lookup["qualified_map"].get(found.group(0), []))
        qualified_ids = {row[0] for row in qualified}
        if len(qualified_ids) == 1:
            prefecture_id, marker, municipality = next(row for row in qualified if row[0] in qualified_ids)
            location_type = "explicit_store_address"
        elif not qualified_ids:
            bare = []
            pattern = lookup["bare_pattern"]
            if pattern:
                for found in pattern.finditer(tail):
                    bare.extend(lookup["bare_map"].get(found.group(0), []))
            if len(bare) != 1:
                continue
            prefecture_id, municipality = bare[0]
            location_type = "contextual_municipality"
        else:
            continue
        fragment = re.split(r"[。！？!?\n；;]", tail, maxsplit=1)[0].strip(" 、,")
        return {
            "prefecture_id": prefecture_id,
            "address": fragment[:160],
            "evidence": "明示された店舗所在地ラベルと公式市区町村辞書",
            "matched_municipality": municipality,
            "location_type": location_type,
        }
    return None


def extract_contextual_store_location(text, by_id, municipalities, index=None):
    """Extract municipality-level routing evidence tied directly to a store movement action."""
    value = _clean(text)
    if not value:
        return None
    lookup = _get_index(index, by_id, municipalities)
    sentences = re.split(r"(?<=[。！？!?])|[\n]", value)
    excluded_context = re.compile(
        r"本社|本店所在地|本社所在地|本店住所|所在地（本社）|登記|本店を構える|"
        r"運営会社.*(?:住所|所在地)|会社概要|住んでいる|在住|出身|おすすめ"
    )
    store_action = r"(?:オープン|開店|出店|開業|営業開始|開設|誕生|閉店|営業終了|閉業|移転|リニューアル|改装|営業再開)"

    def is_branch_name_occurrence(sentence, match_end):
        # A municipality token immediately followed by 店 is often a branch/store name
        # (e.g. 錦町店), not evidence of the store's geographic address.
        return bool(re.match(r"店", sentence[match_end:]))

    def has_store_action_relation(sentence, municipality):
        name = re.escape(municipality)
        forward = name + r"[^。！？!?\n]{0,80}" + store_action
        reverse = store_action + r"[^。！？!?\n]{0,80}" + name
        return bool(re.search(forward, sentence) or re.search(reverse, sentence))

    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence or excluded_context.search(sentence):
            continue
        qualified = []
        pattern = lookup["qualified_pattern"]
        if pattern:
            for found in pattern.finditer(sentence):
                if is_branch_name_occurrence(sentence, found.end()):
                    continue
                for row in lookup["qualified_map"].get(found.group(0), []):
                    if has_store_action_relation(sentence, row[2]):
                        qualified.append(row)
        qualified = [
            row for row in qualified
            if not any(row[2] != other[2] and row[2] in other[2] for other in qualified)
        ]
        qualified_ids = {row[0] for row in qualified}
        qualified_names = {row[2] for row in qualified}
        if len(qualified_ids) == 1 and len(qualified_names) == 1:
            prefecture_id, marker, municipality = qualified[0]
            return {
                "prefecture_id": prefecture_id,
                "address": sentence[:160],
                "evidence": "市区町村名と店舗の営業変更動作が同一文内で近接（住所表記は要確認）",
                "matched_municipality": municipality,
                "location_type": "contextual_municipality",
            }
        if qualified_ids:
            continue
        bare_matches = []
        pattern = lookup["bare_pattern"]
        if pattern:
            for found in pattern.finditer(sentence):
                if is_branch_name_occurrence(sentence, found.end()):
                    continue
                for row in lookup["bare_map"].get(found.group(0), []):
                    # A ward-only token (e.g. 中央区, 北区) is not reliable
                    # without its parent city or prefecture: it can be a suffix
                    # of another municipality such as 新潟市中央区 or
                    # 北九州市小倉北区. Full city+ward names remain routable.
                    if row[1].endswith("区") and "市" not in row[1]:
                        continue
                    if has_store_action_relation(sentence, row[1]):
                        bare_matches.append(row)
        bare_matches = [
            row for row in bare_matches
            if not any(row[1] != other[1] and row[1] in other[1] for other in bare_matches)
        ]
        if len(bare_matches) == 1:
            prefecture_id, municipality = bare_matches[0]
            return {
                "prefecture_id": prefecture_id,
                "address": sentence[:160],
                "evidence": "一意の公式市区町村名と店舗の営業変更動作が同一文内で近接（県名・番地未確認）",
                "matched_municipality": municipality,
                "location_type": "contextual_municipality",
            }
    return None


def enrich_candidate(candidate, by_id, municipalities, municipality_index=None):
    """Add routing evidence while preserving verified address semantics."""
    result = dict(candidate)
    existing = _clean(
        result.get("store_address") or result.get("address")
        or result.get("facility_address") or result.get("location")
    )
    if existing:
        return result

    text_fields = [
        _clean(result.get(key))
        for key in ("title", "article_body_excerpt", "body_excerpt", "description", "summary")
        if _clean(result.get(key))
    ]
    location = None
    for text in text_fields:
        location = extract_labeled_store_location(text, by_id, municipalities, index=municipality_index)
        if location:
            break
    if not location:
        for text in text_fields:
            location = extract_contextual_store_location(text, by_id, municipalities, index=municipality_index)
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
