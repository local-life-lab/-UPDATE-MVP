"""Runtime selection and prefecture-scoped data paths.

The default prefecture keeps the legacy data paths for backward compatibility.
Non-default prefectures are isolated under data/regions/<prefecture_id>/.
"""
import os
from pathlib import Path

from prefecture_config import load_config, PrefectureConfigError

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"


def get_runtime_prefecture():
    config = load_config()
    prefecture_id = os.environ.get("PREFECTURE_ID", config["default_prefecture"]).strip()
    prefecture = config["prefectures"].get(prefecture_id)
    if not prefecture:
        raise PrefectureConfigError(f"unknown PREFECTURE_ID: {prefecture_id}")
    if not prefecture.get("enabled") or not prefecture.get("collection_enabled"):
        raise PrefectureConfigError(
            f"{prefecture_id}: collection is disabled; refusing to run collectors"
        )
    return prefecture


def get_data_file(filename, prefecture=None):
    if Path(filename).name != filename:
        raise ValueError("filename must be a simple file name")
    config = load_config()
    prefecture = prefecture or config["prefectures"][config["default_prefecture"]]
    if prefecture["id"] == config["default_prefecture"]:
        return DATA_DIR / filename
    return DATA_DIR / "regions" / prefecture["id"] / filename


def get_publication_root(prefecture=None):
    """Return the isolated public output directory for one prefecture."""
    config = load_config()
    prefecture = prefecture or config["prefectures"][config["default_prefecture"]]
    public_path = str(prefecture.get("public_path") or "").strip()
    if not public_path:
        if prefecture["id"] != config["default_prefecture"]:
            raise PrefectureConfigError(
                f"{prefecture['id']}: non-default prefecture requires public_path"
            )
        return ROOT
    relative = Path(public_path)
    if relative.is_absolute() or any(part in ("", ".", "..") for part in relative.parts):
        raise PrefectureConfigError(f"{prefecture['id']}: unsafe public_path")
    target = (ROOT / relative).resolve()
    if ROOT.resolve() not in target.parents:
        raise PrefectureConfigError(f"{prefecture['id']}: public_path escapes repository root")
    return target


def get_publication_prefecture():
    """Return the selected prefecture only when collection and publication gates are enabled."""
    config = load_config()
    prefecture_id = os.environ.get("PREFECTURE_ID", config["default_prefecture"]).strip()
    prefecture = config["prefectures"].get(prefecture_id)
    if not prefecture:
        raise PrefectureConfigError(f"unknown PREFECTURE_ID: {prefecture_id}")
    if not prefecture.get("enabled") or not prefecture.get("collection_enabled"):
        raise PrefectureConfigError(f"{prefecture_id}: prefecture is not active")
    if not prefecture.get("publication_enabled", False):
        raise PrefectureConfigError(f"{prefecture_id}: publication is disabled")
    get_publication_root(prefecture)
    return prefecture
