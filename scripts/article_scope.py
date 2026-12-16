"""Canonical prefecture scoping for article records.

A missing prefecture_id is accepted only as a legacy record in the configured
default prefecture. Non-default prefectures must always carry an explicit ID.
"""
from copy import deepcopy


def article_matches_prefecture(article, prefecture_id, default_prefecture_id, allow_legacy_default=False):
    if not isinstance(article, dict):
        return False
    value = str(article.get("prefecture_id") or "").strip()
    if value:
        return value == str(prefecture_id)
    return bool(allow_legacy_default and str(prefecture_id) == str(default_prefecture_id))


def normalize_article_prefecture(article, prefecture, default_prefecture_id, allow_legacy_default=True):
    """Return a scoped copy, or None when the record belongs to another region."""
    prefecture_id = str(prefecture.get("id") or "").strip()
    if not prefecture_id or not article_matches_prefecture(
        article, prefecture_id, default_prefecture_id, allow_legacy_default
    ):
        return None
    normalized = deepcopy(article)
    normalized["prefecture_id"] = prefecture_id
    normalized["prefecture_name"] = str(prefecture.get("name") or "").strip()
    return normalized
