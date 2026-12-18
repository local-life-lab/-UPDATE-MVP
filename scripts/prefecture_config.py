"""Shared prefecture configuration and safety validation."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "data" / "prefecture_config.json"


class PrefectureConfigError(ValueError):
    """Raised when prefecture configuration is unsafe or inconsistent."""


def load_config(path=CONFIG_PATH):
    with Path(path).open(encoding="utf-8") as handle:
        config = json.load(handle)
    if config.get("schema_version") != 1:
        raise PrefectureConfigError("unsupported prefecture config schema_version")
    prefectures = config.get("prefectures")
    if not isinstance(prefectures, dict) or not prefectures:
        raise PrefectureConfigError("prefectures must be a non-empty object")
    default_id = config.get("default_prefecture")
    if default_id not in prefectures:
        raise PrefectureConfigError("default_prefecture is not configured")
    active_ids = []
    public_paths = {}
    for prefecture_id, item in prefectures.items():
        if item.get("id") != prefecture_id:
            raise PrefectureConfigError(f"prefecture id mismatch: {prefecture_id}")
        for field in ("code", "name", "timezone", "site_name", "base_url"):
            if not str(item.get(field) or "").strip():
                raise PrefectureConfigError(f"{prefecture_id}: missing {field}")
        if not isinstance(item.get("municipalities"), list) or not item["municipalities"]:
            raise PrefectureConfigError(f"{prefecture_id}: municipalities must be non-empty")
        public_path = str(item.get("public_path") or "").strip()
        if prefecture_id != default_id and not public_path:
            raise PrefectureConfigError(f"{prefecture_id}: non-default prefecture requires public_path")
        if public_path:
            from pathlib import PurePosixPath
            path = PurePosixPath(public_path)
            if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
                raise PrefectureConfigError(f"{prefecture_id}: unsafe public_path")
            if public_path in public_paths:
                raise PrefectureConfigError(
                    f"{prefecture_id}: public_path conflicts with {public_paths[public_path]}"
                )
            public_paths[public_path] = prefecture_id
        outside_aliases = item.get("outside_location_aliases", {})
        if not isinstance(outside_aliases, dict):
            raise PrefectureConfigError(f"{prefecture_id}: outside_location_aliases must be an object")
        for alias, outside_prefecture in outside_aliases.items():
            if not str(alias).strip() or not str(outside_prefecture).strip():
                raise PrefectureConfigError(f"{prefecture_id}: outside location aliases must be non-empty")
            if outside_prefecture == item["name"]:
                raise PrefectureConfigError(f"{prefecture_id}: outside location alias cannot point to target prefecture")
        if item.get("collection_enabled") and not item.get("enabled"):
            raise PrefectureConfigError(f"{prefecture_id}: collection cannot be enabled while disabled")
        if item.get("publication_enabled") and not item.get("enabled"):
            raise PrefectureConfigError(f"{prefecture_id}: publication cannot be enabled while disabled")
        if item.get("publication_enabled") and not item.get("collection_enabled"):
            raise PrefectureConfigError(f"{prefecture_id}: publication cannot be enabled while collection is disabled")
        sources = item.get("sources", [])
        if not isinstance(sources, list):
            raise PrefectureConfigError(f"{prefecture_id}: sources must be a list")
        for source in sources:
            for field in ("id", "name", "url", "domain", "type", "authority", "usage"):
                if not str(source.get(field) or "").strip():
                    raise PrefectureConfigError(f"{prefecture_id}: source missing {field}")
            if not str(source["url"]).startswith("https://"):
                raise PrefectureConfigError(f"{prefecture_id}: source URL must use HTTPS")
            if source.get("enabled") and not item.get("collection_enabled"):
                raise PrefectureConfigError(f"{prefecture_id}: source enabled while prefecture collection is disabled")
            if item.get("review_only_mode"):
                if source.get("enabled"):
                    raise PrefectureConfigError(f"{prefecture_id}: review-only sources must not use enabled=true")
                if source.get("review_only_enabled") and source.get("usage") != "candidate_discovery":
                    raise PrefectureConfigError(f"{prefecture_id}: only candidate_discovery sources may be review-only enabled")
        if item.get("review_only_mode"):
            if item.get("publication_enabled"):
                raise PrefectureConfigError(f"{prefecture_id}: review-only mode cannot enable publication")
            if item.get("auto_opening", {}).get("enabled"):
                raise PrefectureConfigError(f"{prefecture_id}: review-only mode cannot enable automatic opening publication")
        if item.get("enabled"):
            active_ids.append(prefecture_id)
    if default_id not in active_ids:
        raise PrefectureConfigError("the configured default prefecture must remain enabled")
    for prefecture_id in active_ids:
        if not prefectures[prefecture_id].get("collection_enabled"):
            raise PrefectureConfigError(
                f"{prefecture_id}: enabled prefecture must have collection_enabled=true"
            )
    return config


def get_default_prefecture():
    config = load_config()
    return config["prefectures"][config["default_prefecture"]]
