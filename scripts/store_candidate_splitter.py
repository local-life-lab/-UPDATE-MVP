"""Conservative splitting of multi-store articles into independently routable records."""
import re


def _address_matches(sentence, prefectures, municipalities):
    matches = []
    for prefecture_id, prefecture in prefectures.items():
        pref_name = prefecture.get("name", "")
        for municipality, ids in municipalities.items():
            if prefecture_id not in ids:
                continue
            marker = pref_name + municipality
            pos = sentence.find(marker)
            if pos < 0:
                continue
            tail = sentence[pos:]
            address_match = re.match(r"[^。！？!?、；;]{1,65}", tail)
            address = address_match.group(0).strip(" 、:：")
            # Remove the opening/closing action that often immediately follows an address.
            address = re.sub(
                r"(?:に|で)(?:新たに)?(?:開店|オープン|出店|移転|閉店|営業開始|営業を開始).*$",
                "",
                address,
            ).strip(" 、:：")
            if re.search(r"\d|[一二三四五六七八九十]+丁目|番地|番|号", address[len(marker):]):
                matches.append((prefecture_id, municipality, address))
    return matches


def split_multi_store_candidate(candidate, by_id, municipalities):
    """Split only when every child has one explicit quoted store name and one street address.

    Structured store_records/stores are preferred. Ambiguous prose is returned unchanged.
    """
    structured = candidate.get("store_records") or candidate.get("stores")
    children = []
    if isinstance(structured, list) and len(structured) >= 2:
        for index, store in enumerate(structured, 1):
            if not isinstance(store, dict):
                return [candidate]
            name = str(store.get("store_name") or store.get("name") or "").strip()
            address = str(store.get("store_address") or store.get("address") or "").strip()
            if not name or not address:
                return [candidate]
            child = dict(candidate)
            child.update(store)
            child["store_name"] = name
            child["store_address"] = address
            child["address"] = address
            child["store_split_key"] = str(store.get("id") or name or index)
            child["parent_title"] = candidate.get("title", "")
            child["parent_url"] = candidate.get("url", "")
            children.append(child)
        return children

    # Search every retained text channel; the fetched article excerpt may contain
    # store/address details omitted from the RSS description.
    body = " ".join(
        str(candidate.get(key) or "")
        for key in ("article_body_excerpt", "body_excerpt", "description", "summary")
    )
    sentences = [part.strip() for part in re.split(r"(?<=[。！？!?])|[\\n]", body) if part.strip()]
    for sentence in sentences:
        names = re.findall(r"[「『]([^」』]{2,60})[」』]", sentence)
        addresses = _address_matches(sentence, by_id, municipalities)
        if len(names) != 1 or len(addresses) != 1:
            continue
        prefecture_id, municipality, address = addresses[0]
        name = names[0].strip()
        if not name:
            continue
        child = dict(candidate)
        child["store_name"] = name
        child["store_address"] = address
        child["address"] = address
        child["body_excerpt"] = sentence
        child["article_body_excerpt"] = sentence
        child["store_split_key"] = name
        child["parent_title"] = candidate.get("title", "")
        child["parent_url"] = candidate.get("url", "")
        child["split_prefecture_hint"] = prefecture_id
        child["split_municipality_hint"] = municipality
        children.append(child)

    unique = {}
    for child in children:
        key = (child["store_name"], child["store_address"])
        unique[key] = child
    if len(unique) >= 2:
        return list(unique.values())
    return [candidate]
