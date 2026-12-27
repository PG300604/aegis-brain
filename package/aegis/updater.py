"""GitHub direct update checker and self-updater for AegisBrain.

Checks https://github.com/PG300604/aegis-brain for newer releases/versions
using a local TTL cache so agent bootstrap/briefing stays sub-50ms, surfaces
clear update prompts to agents and users, and applies updates safely while
preserving local ~/.aegis-brain user data (brain.db, taste.json, governance.json).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import get_aegis_dir

GITHUB_REPO = "PG300604/aegis-brain"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RAW_PYPROJECT_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/package/pyproject.toml"
PACKAGE_GIT_SPEC = f"git+https://github.com/{GITHUB_REPO}.git#subdirectory=package"
CACHE_TTL_SECONDS = 6 * 3600

RELEASE_HIGHLIGHTS: Dict[str, List[str]] = {
    "2.6.0": [
        "Cross-CLI Sync (`aegis sync` / `aegis update`): pushes updated directives & skills to Antigravity, Gemini CLI, Claude Code, OpenCode, Hermes & Codex.",
        "Auto-Updated Skills (`aegis skills update`): pulls latest GitHub skills through 4-gate security vetting automatically.",
        "Security & Bug Hardening: XSS, SSRF, CSRF/CORS origin checks, PIN rate-limit, Twilio HMAC & Windows `AegisBrainDaemonKeepAlive` 5-min task.",
        "Token & Workflow Optimization: Fast-Path inline execution (`<=15` lines), Step->Subagent->Hermes/OpenCode orchestration, AST Graph `.next` noise fix & `<=400`-token context.",
    ],
}


def get_current_version() -> str:
    try:
        from . import __version__
        return str(__version__)
    except Exception:
        return "2.6.0"


def _parse_version_tuple(version_str: str) -> Tuple[int, ...]:
    nums = re.findall(r"\d+", str(version_str or ""))
    if not nums:
        return (0,)
    return tuple(int(n) for n in nums[:4])


def is_newer_version(latest: str, current: str) -> bool:
    return _parse_version_tuple(latest) > _parse_version_tuple(current)


def _get_cache_path() -> Path:
    return get_aegis_dir() / "update_check.json"


def _fetch_remote_version(timeout: float = 2.0) -> Optional[Dict[str, str]]:
    headers = {"User-Agent": "AegisBrain-Updater/1.0", "Accept": "application/vnd.github.v3+json"}

    # 1. Try GitHub Releases API first
    try:
        req = urllib.request.Request(LATEST_RELEASE_API, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                tag = str(data.get("tag_name", "")).lstrip("vV").strip()
                if tag:
                    return {
                        "latest_version": tag,
                        "release_url": data.get("html_url", f"https://github.com/{GITHUB_REPO}/releases"),
                        "notes": str(data.get("body", ""))[:280],
                        "source": "github_release",
                    }
    except Exception:
        pass

    # 2. Fallback to raw main/package/pyproject.toml
    try:
        req = urllib.request.Request(RAW_PYPROJECT_URL, headers={"User-Agent": "AegisBrain-Updater/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                text = resp.read().decode("utf-8", errors="replace")
                m = re.search(r'(?m)^version\s*=\s*["\']([^"\']+)["\']', text)
                if m:
                    return {
                        "latest_version": m.group(1).strip(),
                        "release_url": f"https://github.com/{GITHUB_REPO}",
                        "notes": "",
                        "source": "github_main",
                    }
    except Exception:
        pass

    return None


def check_for_updates(force: bool = False, timeout: float = 2.0) -> Dict[str, Any]:
    """Check if a newer AegisBrain version exists on GitHub (6h cache TTL)."""
    current = get_current_version()
    cache_path = _get_cache_path()
    now = time.time()

    if not force and cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if now - float(cached.get("checked_at", 0)) < CACHE_TTL_SECONDS:
                latest = str(cached.get("latest_version", current))
                return {
                    "current_version": current,
                    "latest_version": latest,
                    "update_available": is_newer_version(latest, current),
                    "release_url": cached.get("release_url", f"https://github.com/{GITHUB_REPO}"),
                    "notes": cached.get("notes", ""),
                    "cached": True,
                }
        except Exception:
            pass

    if os.environ.get("AEGIS_OFFLINE") == "1" or os.environ.get("AEGIS_TEST_SANDBOX") == "1":
        return {
            "current_version": current,
            "latest_version": current,
            "update_available": False,
            "release_url": f"https://github.com/{GITHUB_REPO}",
            "notes": "",
            "cached": False,
        }

    remote = _fetch_remote_version(timeout=timeout)
    if not remote:
        return {
            "current_version": current,
            "latest_version": current,
            "update_available": False,
            "release_url": f"https://github.com/{GITHUB_REPO}",
            "notes": "",
            "cached": False,
            "error": "unreachable",
        }

    payload = {
        "checked_at": now,
        "latest_version": remote["latest_version"],
        "release_url": remote["release_url"],
        "notes": remote.get("notes", ""),
        "source": remote.get("source", "github"),
    }
    try:
        cache_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except Exception:
        pass

    return {
        "current_version": current,
        "latest_version": remote["latest_version"],
        "update_available": is_newer_version(remote["latest_version"], current),
        "release_url": remote["release_url"],
        "notes": remote.get("notes", ""),
        "cached": False,
    }


def format_update_notice(info: Optional[Dict[str, Any]] = None) -> str:
    """Return a concise update notice string when a newer version is available, else empty string."""
    res = info or check_for_updates(force=False, timeout=1.2)
    if not res.get("update_available"):
        return ""
    return (
        f"[UPDATE AVAILABLE] AegisBrain v{res['latest_version']} is available on GitHub "
        f"(installed: v{res['current_version']}). Ask the user if they want to update now via `aegis update`."
    )


def _get_settings_path() -> Path:
    return get_aegis_dir() / "config.json"


def is_auto_update_enabled() -> bool:
    """Return True if automatic background GitHub updates are enabled (default True)."""
    env_val = os.environ.get("AEGIS_AUTO_UPDATE")
    if env_val is not None:
        return env_val.strip().lower() in ("1", "true", "yes", "on")
    cfg_p = _get_settings_path()
    if cfg_p.exists():
        try:
            data = json.loads(cfg_p.read_text(encoding="utf-8"))
            if "auto_update" in data:
                return bool(data["auto_update"])
        except Exception:
            pass
    return True


def set_auto_update(enabled: bool) -> bool:
    """Persist automatic GitHub update preference in ~/.aegis-brain/config.json."""
    cfg_p = _get_settings_path()
    data: Dict[str, Any] = {}
    if cfg_p.exists():
        try:
            data = json.loads(cfg_p.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["auto_update"] = bool(enabled)
    cfg_p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return bool(enabled)


def get_whats_new_highlights(version: Optional[str] = None) -> list[str]:
    """Return concise release highlights shown on every `aegis hi` / briefing startup."""
    ver = version or get_current_version()
    items = RELEASE_HIGHLIGHTS.get(ver)
    if items:
        return [f"  • [v{ver}] {line}" for line in items]
    return [f"  • [v{ver}] AegisBrain active. Run `aegis update --check` to check GitHub releases."]


def _find_repo_root() -> Optional[Path]:
    pkg_root = Path(__file__).resolve().parent.parent.parent
    if (pkg_root / ".git").exists():
        return pkg_root
    src_clone = get_aegis_dir() / "src"
    if (src_clone / ".git").exists():
        return src_clone
    return None


def apply_update(cleanup_legacy_seed: bool = True) -> Tuple[bool, str]:
    """Pull/install latest AegisBrain from GitHub while preserving local user data."""
    from .snapshot import create_snapshot
    from .service import is_daemon_running, start_daemon, stop_daemon

    try:
        snap = create_snapshot(name="pre_github_update", reason="Pre-update safety snapshot")
        snap_id = snap.get("snapshot_id", "none")
    except Exception:
        snap_id = "skipped"

    was_running = is_daemon_running()
    if was_running:
        stop_daemon()

    repo_root = _find_repo_root()
    updated_via = ""

    if repo_root:
        pull = subprocess.run(
            ["git", "-C", str(repo_root), "pull", "--ff-only", "origin", "main"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if pull.returncode != 0:
            if was_running:
                start_daemon()
            return False, f"Git pull failed (snapshot {snap_id} preserved): {(pull.stderr or pull.stdout).strip()}"
        updated_via = f"git pull ({repo_root})"
        # Sync updated skills & directives via install.py --yes if present
        installer = repo_root / "package" / "install.py"
        if installer.exists():
            subprocess.run(
                [sys.executable, str(installer), "--yes"],
                capture_output=True,
                text=True,
                timeout=60,
            )
    else:
        uv_bin = shutil.which("uv")
        cmd = (
            [uv_bin, "tool", "install", "--force", PACKAGE_GIT_SPEC]
            if uv_bin and "uv" in str(Path(sys.executable)).lower()
            else [sys.executable, "-m", "pip", "install", "--upgrade", PACKAGE_GIT_SPEC]
        )
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode != 0:
            if was_running:
                start_daemon()
            return False, f"Package upgrade failed: {(res.stderr or res.stdout).strip()}"
        updated_via = "pip/uv GitHub install"

    if cleanup_legacy_seed:
        try:
            from .hooks import purge_author_seed_data
            purge_author_seed_data()
        except Exception:
            pass

    # Synchronize updated directives & skills across all detected CLIs (Antigravity, Claude, OpenCode, Hermes, Codex)
    sync_summary = []
    try:
        from .cli_sync import sync_all_cli_agents
        cli_res = sync_all_cli_agents(configure_directives=True)
        if cli_res.get("detected"):
            sync_summary.append(f"CLIs synced: {', '.join(cli_res['detected'])}")
    except Exception:
        pass
    try:
        from .skill_sync import sync_skills_from_github
        sk_res = sync_skills_from_github(force=True)
        if sk_res.get("bundled_skills") or sk_res.get("updated_skills"):
            sync_summary.append(
                f"skills synced: {len(sk_res.get('bundled_skills', []))} bundled, {len(sk_res.get('updated_skills', []))} updated"
            )
    except Exception:
        pass

    # Record update decision so session start / briefing highlights it
    try:
        from .db import get_current_mode, record_decision
        if get_current_mode() == "public":
            record_decision(
                category="AEGIS_UPDATE",
                title=f"Upgraded to AegisBrain v{get_current_version()}",
                decision="; ".join(sync_summary) if sync_summary else "Synced latest GitHub release and CLI hooks.",
                rationale="Automatic or manual `aegis update` sync from GitHub.",
                tags=["update", "cli-sync"],
            )
    except Exception:
        pass

    # Clear update cache so next check reflects new version
    try:
        cache_p = _get_cache_path()
        if cache_p.exists():
            cache_p.unlink()
    except Exception:
        pass

    if was_running:
        start_daemon()

    extra = f"; {'; '.join(sync_summary)}" if sync_summary else ""
    return True, f"Updated AegisBrain via {updated_via} (snapshot: {snap_id}; local brain.db & config preserved{extra})."
