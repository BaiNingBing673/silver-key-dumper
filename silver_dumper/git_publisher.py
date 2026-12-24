"""Zero-dependency GitHub REST API publisher for pushing verified key outputs to silver-palace-keys."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Optional

DEFAULT_TARGET_REPO = "BaiNingBing673/silver-palace-keys"
DEFAULT_TARGET_BRANCH = "main"
OUTPUT_FILENAMES = ("aes_endpoint.json", "keys.txt", "summary.txt")


def get_app_base_dir() -> str:
    """Resolve base directory beside gui.py or SilverKeyDumper.exe (parent of dist/ when built in-tree)."""
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        if os.path.basename(exe_dir).lower() == "dist":
            return os.path.dirname(exe_dir)
        return exe_dir
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_local_config_path(base_dir: Optional[str] = None) -> str:
    return os.path.join(base_dir or get_app_base_dir(), "config.local.json")


def load_local_config(config_path: Optional[str] = None) -> dict[str, Any]:
    path = config_path or get_local_config_path()
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_local_config_if_exists(updates: dict[str, Any], config_path: Optional[str] = None) -> bool:
    """Persist settings into config.local.json only if it already exists on disk."""
    path = config_path or get_local_config_path()
    if not os.path.isfile(path):
        return False
    data = load_local_config(path)
    data.update(updates)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    return True


def resolve_github_token(config_path: Optional[str] = None) -> str:
    """Read GitHub PAT from GITHUB_TOKEN env var, config.local.json, or `gh auth token`."""
    env_tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if env_tok:
        return env_tok
    cfg = load_local_config(config_path)
    cfg_tok = str(cfg.get("github_token", "")).strip()
    if cfg_tok:
        return cfg_tok
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        res = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=flags,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return ""


@dataclass
class PublishResult:
    status: str  # "pushed", "no_change", "missing_token", "error"
    message: str
    updated_files: list[str]
    skipped_files: list[str]


def _github_request(
    url: str,
    token: str,
    method: str = "GET",
    payload: Optional[dict[str, Any]] = None,
    timeout: int = 30,
) -> tuple[int, dict[str, Any]]:
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "SilverKeyDumper/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    body: Optional[bytes] = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(raw) if raw.strip() else {}
        except Exception:
            err_json = {"message": raw}
        return e.code, err_json


def _sha256_norm(data: bytes) -> str:
    # Normalize CRLF -> LF before comparing text/JSON payloads against GitHub stored blobs
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def publish_keychain_outputs(
    output_dir: str,
    build_version: str,
    config_path: Optional[str] = None,
    repo: Optional[str] = None,
    branch: Optional[str] = None,
    log_cb: Optional[Callable[[str], None]] = None,
) -> PublishResult:
    """
    Push aes_endpoint.json, keys.txt, and summary.txt from output_dir to GitHub via REST API.
    Compares aes_endpoint.json against remote main; skips entirely if identical.
    """
    def log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    token = resolve_github_token(config_path)
    if not token:
        msg = "GitHub token missing (set GITHUB_TOKEN or config.local.json -> github_token)."
        log(f"GitHub push skipped: {msg}")
        return PublishResult("missing_token", msg, [], [])

    cfg = load_local_config(config_path)
    target_repo = (repo or str(cfg.get("target_repo", "")) or DEFAULT_TARGET_REPO).strip()
    target_branch = (branch or str(cfg.get("target_branch", "")) or DEFAULT_TARGET_BRANCH).strip()

    endpoint_local = os.path.join(output_dir, "aes_endpoint.json")
    if not os.path.isfile(endpoint_local):
        msg = f"Local aes_endpoint.json not found in {output_dir}"
        log(f"ERROR: {msg}")
        return PublishResult("error", msg, [], [])

    with open(endpoint_local, "rb") as f:
        local_ep_bytes = f.read()

    # Check remote aes_endpoint.json first to avoid noisy commits when keys are unchanged
    ep_url = f"https://api.github.com/repos/{target_repo}/contents/aes_endpoint.json?ref={urllib.parse.quote(target_branch)}"
    status, remote_ep = _github_request(ep_url, token, method="GET")
    if status == 200 and isinstance(remote_ep, dict) and "content" in remote_ep:
        try:
            remote_ep_bytes = base64.b64decode(remote_ep["content"])
        except Exception:
            remote_ep_bytes = b""
        if _sha256_norm(local_ep_bytes) == _sha256_norm(remote_ep_bytes):
            msg = f"No changes in aes_endpoint.json vs {target_repo}@{target_branch}; skipping push."
            log(msg)
            return PublishResult("no_change", msg, [], list(OUTPUT_FILENAMES))
    elif status not in (200, 404):
        err_detail = remote_ep.get("message", f"HTTP {status}")
        msg = f"GitHub GET aes_endpoint.json failed ({status}): {err_detail}"
        log(f"ERROR: {msg}")
        return PublishResult("error", msg, [], [])

    ver_clean = (build_version or "").strip() or "unknown"
    commit_msg = f"chore(keys): update AES keychain for build {ver_clean}"

    updated: list[str] = []
    skipped: list[str] = []

    for fname in OUTPUT_FILENAMES:
        local_path = os.path.join(output_dir, fname)
        if not os.path.isfile(local_path):
            skipped.append(fname)
            continue

        with open(local_path, "rb") as f:
            local_bytes = f.read()

        get_url = (
            f"https://api.github.com/repos/{target_repo}/contents/{urllib.parse.quote(fname)}"
            f"?ref={urllib.parse.quote(target_branch)}"
        )
        g_status, g_data = _github_request(get_url, token, method="GET")
        if g_status not in (200, 404):
            err_detail = g_data.get("message", f"HTTP {g_status}")
            msg = f"GitHub GET {fname} failed ({g_status}): {err_detail}"
            log(f"ERROR: {msg}")
            return PublishResult("error", msg, updated, skipped)

        remote_sha: Optional[str] = None
        if g_status == 200 and isinstance(g_data, dict):
            remote_sha = g_data.get("sha")
            if "content" in g_data:
                try:
                    remote_bytes = base64.b64decode(g_data["content"])
                    if _sha256_norm(local_bytes) == _sha256_norm(remote_bytes):
                        skipped.append(fname)
                        continue
                except Exception:
                    pass

        put_url = f"https://api.github.com/repos/{target_repo}/contents/{urllib.parse.quote(fname)}"
        put_payload: dict[str, Any] = {
            "message": commit_msg,
            "content": base64.b64encode(local_bytes).decode("ascii"),
            "branch": target_branch,
        }
        if remote_sha:
            put_payload["sha"] = remote_sha

        p_status, p_data = _github_request(put_url, token, method="PUT", payload=put_payload)
        if p_status not in (200, 201):
            err_detail = p_data.get("message", f"HTTP {p_status}")
            msg = f"GitHub PUT {fname} failed ({p_status}): {err_detail}"
            log(f"ERROR: {msg}")
            return PublishResult("error", msg, updated, skipped)

        updated.append(fname)
        log(f"Pushed {fname} -> {target_repo}@{target_branch}")

    if not updated:
        msg = f"All output files already match {target_repo}@{target_branch}."
        log(msg)
        return PublishResult("no_change", msg, updated, skipped)

    msg = f"Published {', '.join(updated)} to {target_repo}@{target_branch} ({commit_msg})"
    log(msg)
    return PublishResult("pushed", msg, updated, skipped)
