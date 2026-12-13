#!/usr/bin/env python3
"""Synchronize review-only candidate data and private publication approvals."""
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from prefecture_config import load_config
from prefecture_runtime import get_data_file, get_publication_prefecture

ROOT = Path(__file__).resolve().parent.parent
PRIVATE_REPO = "local-life-lab/yamaguchi-review-private"
API = "https://api.github.com"
TOKEN = os.environ.get("PRIVATE_REVIEW_TOKEN", "").strip()
HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "yamaguchi-local-update",
}

def request(method, path, payload=None):
    if not TOKEN:
        raise SystemExit("PRIVATE_REVIEW_TOKEN is not configured")
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(API + path, data=data, headers=HEADERS, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read()
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise SystemExit(f"Private repository API failed ({exc.code}): {detail}") from exc

def read_json(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))

def prefecture_paths(prefecture):
    prefecture_id = prefecture["id"]
    is_default = prefecture_id == load_config()["default_prefecture"]
    if is_default:
        return {
            "source_checks": ("data/source_checks.json", "incoming/source_checks.json"),
            "rss_candidates": ("data/rss_candidates.json", "incoming/rss_candidates.json"),
            "drafts": ("data/drafts.json", "incoming/drafts.json"),
            "approvals_remote": "data/publication_approvals.json",
        }
    prefix = f"incoming/{prefecture_id}"
    return {
        "source_checks": (str(get_data_file("source_checks.json", prefecture).relative_to(ROOT)), f"{prefix}/source_checks.json"),
        "rss_candidates": (str(get_data_file("rss_candidates.json", prefecture).relative_to(ROOT)), f"{prefix}/rss_candidates.json"),
        "drafts": (str(get_data_file("drafts.json", prefecture).relative_to(ROOT)), f"{prefix}/drafts.json"),
        "approvals_remote": f"data/{prefecture_id}/publication_approvals.json",
    }


def put_private(local_path, remote_path, prefecture):
    raw = (ROOT / local_path).read_bytes()
    parsed = json.loads(raw.decode("utf-8"))
    key = "drafts" if local_path.endswith("drafts.json") else "candidates"
    rows = parsed.get(key, [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise SystemExit(f"{local_path}: candidate data must be an array of objects")
    for row in rows:
        if isinstance(row, dict):
            row.setdefault("prefecture_id", prefecture["id"])
    unsafe = [
        row for row in rows
        if row.get("status") != "未確認・公開禁止"
        or (row.get("prefecture_id") and row.get("prefecture_id") != prefecture["id"])
    ]
    if unsafe:
        raise SystemExit(f"{local_path}: unsafe or cross-prefecture candidate(s): {len(unsafe)}")
    raw = (json.dumps(parsed, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    api_path = f"/repos/{PRIVATE_REPO}/contents/{remote_path}"
    try:
        current = request("GET", api_path + "?ref=main")
        sha = current.get("sha")
    except SystemExit as exc:
        if "API failed (404)" in str(exc):
            sha = None
        else:
            raise
    payload = {
        "message": f"Update private review candidates: {prefecture['id']}/{Path(local_path).name}",
        "content": base64.b64encode(raw).decode("ascii"),
        "branch": "main",
    }
    if sha:
        payload["sha"] = sha
    request("PUT", api_path, payload)
    print(f"Uploaded private review data: {prefecture['id']}/{Path(local_path).name} ({len(rows)} records)")


def download_private_file(remote_path, local_path, prefecture):
    result = request("GET", f"/repos/{PRIVATE_REPO}/contents/{remote_path}?ref=main")
    if result.get("encoding") != "base64" or not result.get("content"):
        raise SystemExit(f"Private file is missing or has an unsupported encoding: {remote_path}")
    raw = base64.b64decode(result["content"])
    parsed = json.loads(raw.decode("utf-8"))
    rows = parsed.get("drafts", [])
    unsafe = [
        row for row in rows
        if row.get("status") != "未確認・公開禁止"
        or (row.get("prefecture_id") and row.get("prefecture_id") != prefecture["id"])
    ]
    if unsafe:
        raise SystemExit(f"{remote_path}: private drafts contain unsafe or cross-prefecture records")
    target = ROOT / local_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    return parsed

def upload_source_quality_history():
    """Persist bounded quality snapshots in the private review repository."""
    from datetime import datetime, timezone
    from source_quality_history import append_snapshot

    report_path = ROOT / "data" / "source_quality_report.json"
    if not report_path.exists():
        raise SystemExit("Source quality report is missing")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    remote_path = "data/source_quality_history.json"
    api_path = f"/repos/{PRIVATE_REPO}/contents/{remote_path}"
    try:
        current = request("GET", api_path + "?ref=main")
        sha = current.get("sha")
        raw = base64.b64decode(current.get("content", ""))
        history = json.loads(raw.decode("utf-8"))
    except SystemExit as exc:
        if "API failed (404)" in str(exc):
            sha = None
            history = {"snapshots": []}
        else:
            raise
    timestamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    updated = append_snapshot(history, report, timestamp)
    payload = {
        "message": "Update source quality history",
        "content": base64.b64encode(
            (json.dumps(updated, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        ).decode("ascii"),
        "branch": "main",
    }
    if sha:
        payload["sha"] = sha
    request("PUT", api_path, payload)
    print(f"Saved source quality history: {len(updated['snapshots'])} snapshots")


def download_approvals(prefecture):
    paths = prefecture_paths(prefecture)
    if not prefecture.get("publication_enabled", False):
        raise SystemExit(f"{prefecture['id']}: publication is disabled")
    approval_local = str(get_data_file("publication_approvals.json", prefecture).relative_to(ROOT))
    data = download_private_file(paths["approvals_remote"], approval_local, prefecture)
    if not isinstance(data.get("approved_ids"), list) or not isinstance(data.get("reviewed_articles"), dict):
        raise SystemExit("Private approval JSON schema is invalid")
    drafts_local, drafts_remote = paths["drafts"]
    drafts = download_private_file(drafts_remote, drafts_local, prefecture)
    print(f"Loaded private approvals: {prefecture['id']} / {len(data['approved_ids'])} approved ID(s)")
    print(f"Loaded private drafts: {prefecture['id']} / {len(drafts.get('drafts', []))} review-only record(s)")


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in {"upload", "download"}:
        raise SystemExit("Usage: private_review_sync.py upload|download")
    config = load_config()
    prefecture_id = os.environ.get("PREFECTURE_ID", config["default_prefecture"]).strip()
    prefecture = config["prefectures"].get(prefecture_id)
    if not prefecture:
        raise SystemExit(f"Unknown PREFECTURE_ID: {prefecture_id}")
    global PRIVATE_REPO
    PRIVATE_REPO = str(prefecture.get("private_review_repo") or PRIVATE_REPO).strip()
    paths = prefecture_paths(prefecture)
    if sys.argv[1] == "upload":
        if not prefecture.get("enabled") or not prefecture.get("collection_enabled"):
            raise SystemExit(f"{prefecture_id}: collection is disabled; private upload refused")
        for key in ("source_checks", "rss_candidates", "drafts"):
            local_path, remote_path = paths[key]
            if not (ROOT / local_path).exists():
                raise SystemExit(f"Missing prefecture collection file: {local_path}")
            put_private(local_path, remote_path, prefecture)
        if prefecture_id == config["default_prefecture"]:
            upload_source_quality_history()
    else:
        download_approvals(get_publication_prefecture())

if __name__ == "__main__":
    main()
