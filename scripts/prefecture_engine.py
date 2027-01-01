"""Shared prefecture engine: one pipeline, 47 prefectures.

Every prefecture uses the same stages: collect -> route by the municipality
master -> six-item gate -> human approval or strict auto-publication ->
prefecture-isolated public data -> SEO pages. A prefecture is activated by
configuration and source verification, never by copying Yamaguchi code.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG_PATH = ROOT / "data" / "prefecture_catalog.json"
CONFIG_PATH = ROOT / "data" / "prefecture_config.json"
MASTER_PATH = ROOT / "data" / "municipality_master.json"
BASE_URL = "https://local-life-lab.github.io/-UPDATE-MVP/"


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def municipalities_for(prefecture_name, master=None):
    master = master if master is not None else load_json(MASTER_PATH)
    return [
        str(record.get("name") or record.get("municipality_name") or "").strip()
        for record in master.get("records", [])
        if record.get("prefecture_name") == prefecture_name
        and str(record.get("name") or record.get("municipality_name") or "").strip()
    ]


def build_prefecture_config(catalog_item, master=None):
    """Build a safe review-only config entry for any catalog prefecture."""
    prefecture_id = catalog_item["id"]
    municipalities = municipalities_for(catalog_item["name"], master)
    if not municipalities:
        raise ValueError(f"{prefecture_id}: no municipalities in master")
    is_default = prefecture_id == "yamaguchi"
    return {
        "id": prefecture_id,
        "code": catalog_item["code"],
        "name": catalog_item["name"],
        "enabled": True,
        "collection_enabled": True,
        "review_only_mode": not is_default,
        "publication_enabled": is_default,
        "timezone": "Asia/Tokyo",
        "site_name": "ローカルマップ",
        "base_url": BASE_URL if is_default else f"{BASE_URL}{prefecture_id}/",
        "public_path": "" if is_default else prefecture_id,
        "municipalities": municipalities,
        "sources": [],
        "sources_status": "全国共通エンジンで候補収集・振り分け・6項目判定を行う。県別公式情報源の検証が終わるまで審査専用。",
        "auto_opening": {"enabled": False, "allowed_domains": []},
        "brand_label": prefecture_id.upper(),
    }


def activation_readiness(prefecture, catalog_item=None):
    """Explain what blocks a prefecture from public activation."""
    blockers = []
    if not prefecture.get("municipalities"):
        blockers.append("municipalities_missing")
    sources = prefecture.get("sources") or []
    verified_sources = [
        source for source in sources
        if source.get("review_only_enabled") or source.get("enabled")
    ]
    # Yamaguchi predates per-prefecture source config; its verified sources
    # live in the legacy collectors and its publication pipeline is active.
    legacy_verified = (
        prefecture.get("id") == "yamaguchi"
        and prefecture.get("publication_enabled")
        and not prefecture.get("review_only_mode")
    )
    # Per-prefecture source verification is no longer a publication blocker:
    # the six-item official-source gate is evaluated per candidate, so a
    # routed prefecture can publish candidates that pass it. Verified
    # prefecture sources remain useful for collection quality only.
    if prefecture.get("review_only_mode"):
        blockers.append("review_only_mode")
    if not prefecture.get("publication_enabled"):
        blockers.append("publication_disabled")
    if catalog_item is not None and catalog_item.get("status") != "active":
        blockers.append("catalog_not_active")
    return {
        "prefecture_id": prefecture.get("id", ""),
        "prefecture_name": prefecture.get("name", ""),
        "ready_for_publication": not blockers,
        "blockers": blockers,
        "municipality_count": len(prefecture.get("municipalities") or []),
        "verified_source_count": len(verified_sources),
        "public_path": prefecture.get("public_path", ""),
        "data_path": (
            "data/published.json" if prefecture.get("id") == "yamaguchi"
            else f"data/regions/{prefecture.get('id')}/published.json"
        ),
    }


def engine_status(catalog=None, config=None, master=None):
    """Status for all 47 prefectures, configured or buildable on demand."""
    catalog = catalog if catalog is not None else load_json(CATALOG_PATH)
    config = config if config is not None else load_json(CONFIG_PATH)
    configured = config.get("prefectures", {})
    rows = []
    for item in catalog.get("prefectures", []):
        prefecture = configured.get(item["id"]) or build_prefecture_config(item, master)
        row = activation_readiness(prefecture, item)
        row["configured"] = item["id"] in configured
        row["catalog_status"] = item.get("status", "")
        rows.append(row)
    return {
        "prefecture_count": len(rows),
        "configured_count": sum(1 for row in rows if row["configured"]),
        "publication_ready_count": sum(1 for row in rows if row["ready_for_publication"]),
        "prefectures": rows,
    }
