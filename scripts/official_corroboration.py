#!/usr/bin/env python3
"""Corroborate secondary-source candidates against their official links.

Regional media often link the store's official site. This stage follows
those links and marks a candidate official only when the official page
itself confirms the store name, the event date, and the movement
(opening/closing/relocation/renovation). Anything less stays in human
approval. It never relaxes the six-item gate.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from national_publication_gate import MOVEMENT_STATUS, clean

# Social pages rarely expose post text to a plain fetch, and a profile
# page alone cannot confirm an event. Only fetchable official pages count.
FETCHABLE_KINDS = ("行政公式候補", "企業発表候補", "検証済み公式ドメイン候補",
                   "店舗・企業公式サイト候補")


def date_variants(iso_date):
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", clean(iso_date))
    if not match:
        return []
    year, month, day = (int(part) for part in match.groups())
    return [
        f"{year}年{month}月{day}日",
        f"{year}/{month}/{day}", f"{year}/{month:02d}/{day:02d}",
        f"{year}.{month}.{day}", f"{year}-{month:02d}-{day:02d}",
        f"{month}月{day}日",
    ]


def movement_terms(status):
    for label, terms in MOVEMENT_STATUS:
        if clean(status).startswith(label):
            return terms
    return ()


def corroborate_candidate(candidate, fetcher):
    """Return the corroborating official URL, or '' when unconfirmed."""
    values = candidate.get("six_item_values") or {}
    store_name = clean(values.get("store_name"))
    variants = date_variants(values.get("event_date"))
    terms = movement_terms(values.get("business_status"))
    if not store_name or not variants or not terms:
        return ""
    for link in candidate.get("official_link_candidates") or []:
        if not isinstance(link, dict):
            continue
        if not clean(link.get("kind")).startswith(FETCHABLE_KINDS):
            continue
        url = clean(link.get("url"))
        if not url:
            continue
        try:
            result = fetcher(url)
        except Exception:
            continue
        text = clean((result or {}).get("excerpt"))
        if not text:
            continue
        if store_name not in text:
            continue
        if not any(variant in text for variant in variants):
            continue
        if not any(term in text for term in terms):
            continue
        return url
    return ""


def apply_corroboration(candidate, fetcher):
    """Mark official only on a full official-page match; return URL or ''."""
    url = corroborate_candidate(candidate, fetcher)
    if url:
        candidate = dict(candidate)
        candidate["official_source_verified"] = True
        candidate["official_corroboration_url"] = url
    return candidate, url
