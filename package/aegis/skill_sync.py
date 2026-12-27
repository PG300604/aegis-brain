"""GitHub-driven Auto-Updated Skills Sync Engine for AegisBrain.

Synchronizes bundled AegisBrain skills and tracks upstream GitHub-sourced
skills in `.skills_manifest.json` using pure Python stdlib. Every fetched skill
is evaluated via `aegis.armory.evaluate_skill_security` before registration or
distribution to local CLI skill directories.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .armory import evaluate_skill_security, get_armory_dir, init_armory_db, register_skill
from .config import get_aegis_dir

AEGIS_GITHUB_REPO = "PG300604/aegis-brain"
CACHE_TTL_SECONDS = 6 * 3600

MAX_EXTERNAL_SKILLS_PER_RUN = 10
ALLOWED_GITHUB_HOSTS = frozenset({"api.github.com", "raw.githubusercontent.com"})
_SKILL_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
_GITHUB_SLUG_RE = re.compile(r"^[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+$")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_offline_or_sandbox() -> bool:
    return (
        os.environ.get("AEGIS_OFFLINE") == "1"
        or os.environ.get("AEGIS_TEST_SANDBOX") == "1"
    )


def _get_state_path() -> Path:
    return get_aegis_dir() / "skill_sync_state.json"


def _get_cache_path() -> Path:
    return get_aegis_dir() / "skill_sync_cache.json"


def _default_state() -> Dict[str, Any]:
    return {
        "last_checked_at": None,
        "last_checked_ts": 0.0,
        "last_updated_at": None,
        "updated_skills": [],
        "bundled_skills": [],
        "tracked_external_count": 0,
        "skill_refs": {},
        "last_summary": "",
    }


def get_skill_sync_state() -> Dict[str, Any]:
    """Load persisted skill sync state from `skill_sync_state.json`."""
    state = _default_state()
    state_path = _get_state_path()
    if state_path.exists():
        try:
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state.update(loaded)
        except Exception:
            pass
    if not isinstance(state.get("updated_skills"), list):
        state["updated_skills"] = []
    if not isinstance(state.get("bundled_skills"), list):
        state["bundled_skills"] = []
    if not isinstance(state.get("skill_refs"), dict):
        state["skill_refs"] = {}
    return state


def _save_skill_sync_state(state: Dict[str, Any]) -> None:
    try:
        state_path = _get_state_path()
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except Exception:
        pass


def _is_allowed_github_url(url: str) -> bool:
    """Strict SSRF guard: allow only HTTPS to api.github.com or raw.githubusercontent.com."""
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return False
    if parsed.scheme != "https":
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_GITHUB_HOSTS:
        return False
    if parsed.port not in (None, 443):
        return False
    return True


def _fetch_text(url: str, timeout: float = 3.0, accept: str = "application/vnd.github.v3+json") -> Optional[str]:
    if _is_offline_or_sandbox() or not _is_allowed_github_url(url):
        return None
    headers = {
        "User-Agent": "AegisBrain-SkillSync/1.0",
        "Accept": accept,
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return resp.read().decode("utf-8", errors="replace")
    except Exception:
        return None
    return None


def _fetch_json(url: str, timeout: float = 3.0) -> Optional[Any]:
    raw = _fetch_text(url, timeout=timeout, accept="application/vnd.github.v3+json")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def _find_repo_root() -> Optional[Path]:
    pkg_root = Path(__file__).resolve().parent.parent.parent
    if (pkg_root / "skills").is_dir():
        return pkg_root
    src_clone = get_aegis_dir() / "src"
    if (src_clone / "skills").is_dir():
        return src_clone
    return None


def _sha256_short(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _discover_local_bundled_skills() -> Dict[str, Dict[str, Any]]:
    """Read local `skills/*/SKILL.md` from bundled repo root."""
    repo_root = _find_repo_root()
    if not repo_root:
        return {}
    skills_dir = repo_root / "skills"
    found: Dict[str, Dict[str, Any]] = {}
    try:
        for entry in sorted(skills_dir.iterdir()):
            if not entry.is_dir() or not _SKILL_NAME_RE.fullmatch(entry.name):
                continue
            skill_md = entry / "SKILL.md"
            if skill_md.is_file():
                content = skill_md.read_text(encoding="utf-8", errors="replace")
                found[entry.name] = {
                    "name": entry.name,
                    "ref": _sha256_short(content),
                    "source": "local_bundled",
                    "content": content,
                    "path": str(skill_md),
                }
    except Exception:
        pass
    return found


def _parse_github_slug(source_url: str) -> Optional[str]:
    """Extract `owner/repo` from an `https://github.com/...` URL."""
    if not isinstance(source_url, str) or not source_url.startswith("https://github.com/"):
        return None
    parsed = urllib.parse.urlparse(source_url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() != "github.com":
        return None
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    slug = f"{owner}/{repo}"
    if not _GITHUB_SLUG_RE.fullmatch(slug):
        return None
    return slug


def _load_external_manifest(home: Path) -> List[Dict[str, str]]:
    """Load GitHub-sourced skills from `~/.gemini/config/skills/.skills_manifest.json`."""
    manifest_path = home / ".gemini" / "config" / "skills" / ".skills_manifest.json"
    if not manifest_path.is_file():
        return []
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return []

    skills_obj = data.get("skills") if isinstance(data, dict) else None
    if not isinstance(skills_obj, dict):
        return []

    tracked: List[Dict[str, str]] = []
    for key, info in skills_obj.items():
        if not isinstance(info, dict):
            continue
        source = str(info.get("source") or "").strip()
        if not source.startswith("https://github.com/"):
            continue
        slug = _parse_github_slug(source)
        if not slug:
            continue
        tracked.append({
            "name": str(info.get("name") or key),
            "source": source,
            "slug": slug,
            "commit_hash": str(info.get("commit_hash") or "").strip(),
        })
    return tracked


def _fetch_upstream_bundled_tree(timeout: float = 3.0) -> Optional[Dict[str, str]]:
    """Query GitHub recursive git tree for `skills/<name>/SKILL.md`."""
    tree_url = f"https://api.github.com/repos/{AEGIS_GITHUB_REPO}/git/trees/main?recursive=1"
    data = _fetch_json(tree_url, timeout=timeout)
    if not isinstance(data, dict) or not isinstance(data.get("tree"), list):
        return None
    skills: Dict[str, str] = {}
    for item in data["tree"]:
        if not isinstance(item, dict) or item.get("type") != "blob":
            continue
        rel = str(item.get("path") or "")
        parts = rel.split("/")
        if len(parts) == 3 and parts[0] == "skills" and parts[2] == "SKILL.md":
            name = parts[1]
            if _SKILL_NAME_RE.fullmatch(name):
                skills[name] = str(item.get("sha") or "")[:12]
    return skills


def check_upstream_skills_updates(
    timeout: float = 3.0,
    force: bool = False,
    home_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Check GitHub for bundled Aegis skills and tracked external GitHub skills."""
    home = home_dir or Path.home()
    state = get_skill_sync_state()
    now = time.time()
    cache_path = _get_cache_path()
    offline = _is_offline_or_sandbox()

    if not force and not offline and cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and (now - float(cached.get("checked_ts", 0.0))) < CACHE_TTL_SECONDS:
                res = dict(cached)
                res["cached"] = True
                return res
        except Exception:
            pass

    external_entries = _load_external_manifest(home)
    tracked_external_count = len(external_entries)
    local_bundled = _discover_local_bundled_skills()
    known_refs: Dict[str, str] = state.get("skill_refs", {})

    bundled_updates: List[Dict[str, Any]] = []
    external_updates: List[Dict[str, Any]] = []
    bundled_names: List[str] = sorted(local_bundled.keys())
    error: Optional[str] = None

    if offline:
        for name, info in local_bundled.items():
            old_ref = known_refs.get(name)
            if old_ref != info["ref"]:
                bundled_updates.append({
                    "name": name,
                    "source": "local_bundled",
                    "old_ref": old_ref or "",
                    "new_ref": info["ref"],
                })
    else:
        repo_root = _find_repo_root()
        remote_tree = _fetch_upstream_bundled_tree(timeout=timeout)
        if remote_tree is not None:
            bundled_names = sorted(remote_tree.keys())
            for name, new_ref in remote_tree.items():
                old_ref = known_refs.get(name)
                if old_ref != new_ref:
                    bundled_updates.append({
                        "name": name,
                        "source": f"https://github.com/{AEGIS_GITHUB_REPO}",
                        "old_ref": old_ref or "",
                        "new_ref": new_ref,
                    })
        elif repo_root and (repo_root / ".git").exists():
            for name, info in local_bundled.items():
                old_ref = known_refs.get(name)
                if old_ref != info["ref"]:
                    bundled_updates.append({
                        "name": name,
                        "source": "local_git",
                        "old_ref": old_ref or "",
                        "new_ref": info["ref"],
                    })
        else:
            error = "github_unreachable"

        for entry in external_entries[:MAX_EXTERNAL_SKILLS_PER_RUN]:
            commits_url = f"https://api.github.com/repos/{entry['slug']}/commits?per_page=1"
            commits = _fetch_json(commits_url, timeout=timeout)
            if not isinstance(commits, list) or not commits:
                continue
            latest_sha = str(commits[0].get("sha") or "").strip()
            old_sha = entry.get("commit_hash") or ""
            if latest_sha and old_sha and latest_sha != old_sha:
                external_updates.append({
                    "name": entry["name"],
                    "source": entry["source"],
                    "old_ref": old_sha[:12],
                    "new_ref": latest_sha[:12],
                })

    checked_at = _utc_now_iso()
    result: Dict[str, Any] = {
        "checked_at": checked_at,
        "checked_ts": now,
        "offline": offline,
        "cached": False,
        "bundled_skills": bundled_names,
        "bundled_updates": bundled_updates,
        "external_updates": external_updates,
        "tracked_external_count": tracked_external_count,
        "checked_external_count": 0 if offline else min(tracked_external_count, MAX_EXTERNAL_SKILLS_PER_RUN),
        "updates_available": bool(bundled_updates or external_updates),
    }
    if error:
        result["error"] = error

    state["last_checked_at"] = checked_at
    state["last_checked_ts"] = now
    state["tracked_external_count"] = tracked_external_count
    if bundled_names:
        state["bundled_skills"] = bundled_names
    _save_skill_sync_state(state)

    if not offline and not error:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        except Exception:
            pass

    return result


def _get_cli_skill_targets(home: Path) -> List[Tuple[str, Path]]:
    targets: List[Tuple[str, Path]] = [
        ("gemini", home / ".gemini" / "config" / "skills"),
        ("antigravity", home / ".gemini" / "antigravity" / "skills"),
        ("claude", home / ".claude" / "skills"),
        ("opencode", home / ".config" / "opencode" / "skills"),
        ("hermes_home", home / ".hermes" / "skills"),
        ("codex", home / ".codex" / "skills"),
    ]
    if home == Path.home():
        localappdata = os.environ.get("LOCALAPPDATA")
        if localappdata:
            targets.append(("hermes_local", Path(localappdata) / "hermes" / "skills"))
    else:
        targets.append(("hermes_local", home / "AppData" / "Local" / "hermes" / "skills"))
    return targets


def _resolve_armory_dir(home: Path) -> Path:
    env_path = os.environ.get("AEGIS_ARMORY_DIR")
    if env_path:
        p = Path(env_path)
    elif home != Path.home():
        p = home / ".aegis-brain" / "armory"
    else:
        p = get_armory_dir()
    p.mkdir(parents=True, exist_ok=True)
    (p / ".quarantine").mkdir(parents=True, exist_ok=True)
    return p


def _distribute_skill_to_clis(name: str, content: str, home: Path) -> List[str]:
    """Write clean skill SKILL.md to detected CLI skill folders whose parent exists."""
    distributed: List[str] = []
    for cli_label, skills_root in _get_cli_skill_targets(home):
        if not skills_root.parent.exists() and not skills_root.exists():
            continue
        try:
            dest_dir = skills_root / name
            dest_dir.mkdir(parents=True, exist_ok=True)
            (dest_dir / "SKILL.md").write_text(content, encoding="utf-8")
            distributed.append(f"{cli_label}:{dest_dir}")
        except Exception:
            continue
    return distributed


def sync_skills_from_github(
    force: bool = False,
    home_dir: Optional[Path] = None,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """Fetch, security-scan, register in armory, and distribute Aegis skills."""
    home = home_dir or Path.home()
    offline = _is_offline_or_sandbox()
    state = get_skill_sync_state()
    now = time.time()
    now_iso = _utc_now_iso()

    armory_dir = _resolve_armory_dir(home)
    init_armory_db(db_path=armory_dir / "armory.db")

    external_entries = _load_external_manifest(home)
    tracked_external_count = len(external_entries)
    local_bundled = _discover_local_bundled_skills()
    known_refs: Dict[str, str] = dict(state.get("skill_refs") or {})

    # Candidate skills: {name: (source, new_ref, content_or_None)}
    candidates: Dict[str, Tuple[str, str, Optional[str]]] = {}
    used_network = False

    if not offline:
        remote_tree = _fetch_upstream_bundled_tree(timeout=timeout)
        if remote_tree:
            used_network = True
            for name, sha in remote_tree.items():
                candidates[name] = (
                    f"https://raw.githubusercontent.com/{AEGIS_GITHUB_REPO}/main/skills/{name}/SKILL.md",
                    sha,
                    None,
                )

    if not candidates:
        for name, info in local_bundled.items():
            candidates[name] = ("local_bundled", info["ref"], info["content"])

    synced_skills: List[str] = []
    updated_records: List[Dict[str, Any]] = []
    quarantined_skills: List[Dict[str, Any]] = []
    distributed_targets: List[str] = []
    errors: List[str] = []

    for name in sorted(candidates.keys()):
        if not _SKILL_NAME_RE.fullmatch(name):
            continue
        source_ref, new_ref, content = candidates[name]
        old_ref = known_refs.get(name, "")

        # Skip unchanged network fetches when not forced
        if not force and old_ref and new_ref and old_ref == new_ref and content is None:
            synced_skills.append(name)
            continue

        if content is None:
            raw_url = f"https://raw.githubusercontent.com/{AEGIS_GITHUB_REPO}/main/skills/{name}/SKILL.md"
            fetched = _fetch_text(raw_url, timeout=timeout, accept="text/plain")
            if fetched is None:
                if name in local_bundled:
                    content = local_bundled[name]["content"]
                    new_ref = local_bundled[name]["ref"]
                    source_ref = "local_bundled_fallback"
                else:
                    errors.append(f"{name}: fetch_failed")
                    continue
            else:
                content = fetched
                if not new_ref:
                    new_ref = _sha256_short(content)

        # Security Gate BEFORE writing or registering anywhere
        sec = evaluate_skill_security(content)
        reg = register_skill(
            name=name,
            content=content,
            source=source_ref,
            armory_dir=armory_dir,
        )

        if not sec.get("passed") or reg.get("status") != "active":
            quarantined_skills.append({
                "name": name,
                "source": source_ref,
                "score": sec.get("score", 0),
                "violations": sec.get("violations", []),
            })
            continue

        synced_skills.append(name)
        distributed_targets.extend(_distribute_skill_to_clis(name, content, home))

        if force or old_ref != new_ref:
            known_refs[name] = new_ref
            updated_records.append({
                "name": name,
                "source": source_ref,
                "old_ref": old_ref,
                "new_ref": new_ref,
                "updated_at": now_iso,
            })

    summary = ""
    if updated_records or quarantined_skills:
        parts: List[str] = []
        if updated_records:
            names = ", ".join(item["name"] for item in updated_records[:6])
            parts.append(f"synced {len(updated_records)} skill(s): {names}")
        if quarantined_skills:
            q_names = ", ".join(item["name"] for item in quarantined_skills)
            parts.append(f"quarantined {len(quarantined_skills)} unsafe skill(s): {q_names}")
        summary = "; ".join(parts)

    state["last_checked_at"] = now_iso
    state["last_checked_ts"] = now
    state["bundled_skills"] = sorted(candidates.keys())
    state["tracked_external_count"] = tracked_external_count
    state["skill_refs"] = known_refs
    if updated_records:
        state["last_updated_at"] = now_iso
        state["updated_skills"] = updated_records[-25:]
    if summary:
        state["last_summary"] = summary
    _save_skill_sync_state(state)

    return {
        "offline": offline,
        "used_network": used_network,
        "checked_at": now_iso,
        "last_updated_at": state.get("last_updated_at"),
        "bundled_skills": state["bundled_skills"],
        "synced_skills": synced_skills,
        "updated_skills": updated_records,
        "quarantined_skills": quarantined_skills,
        "distributed_count": len(distributed_targets),
        "distributed_targets": distributed_targets,
        "tracked_external_count": tracked_external_count,
        "errors": errors,
        "summary": summary or "All bundled skills up to date.",
    }


def _ascii_safe(value: Any) -> str:
    return str(value).encode("ascii", errors="replace").decode("ascii")


def format_skill_sync_report(status: Optional[Dict[str, Any]] = None) -> str:
    """Format a Windows PowerShell-safe ASCII summary of skill sync state."""
    data = status if isinstance(status, dict) else get_skill_sync_state()

    bundled = data.get("bundled_skills") or []
    updated = data.get("updated_skills") or data.get("bundled_updates") or []
    external_updates = data.get("external_updates") or []
    quarantined = data.get("quarantined_skills") or []
    tracked_ext = int(data.get("tracked_external_count") or 0)
    checked_at = data.get("last_checked_at") or data.get("checked_at") or "never"
    updated_at = data.get("last_updated_at") or "never"

    lines = [
        "AegisBrain Skill Sync Report",
        f"  Repo: {AEGIS_GITHUB_REPO}",
        f"  Last Checked: {_ascii_safe(checked_at)}",
        f"  Last Updated: {_ascii_safe(updated_at)}",
        f"  Bundled Skills ({len(bundled)}): {_ascii_safe(', '.join(bundled) if bundled else 'none')}",
        f"  Tracked External GitHub Skills: {tracked_ext}",
    ]

    if updated:
        names = ", ".join(str(item.get("name", "?")) for item in updated[:8])
        lines.append(f"  Updated Skills ({len(updated)}): {_ascii_safe(names)}")
    else:
        lines.append("  Updated Skills: 0")

    if external_updates:
        ext_names = ", ".join(str(item.get("name", "?")) for item in external_updates[:8])
        lines.append(f"  External Updates Available ({len(external_updates)}): {_ascii_safe(ext_names)}")

    if quarantined:
        q_names = ", ".join(str(item.get("name", "?")) for item in quarantined)
        lines.append(f"  [WARN] Quarantined Skills ({len(quarantined)}): {_ascii_safe(q_names)}")

    summary = data.get("summary") or data.get("last_summary")
    if summary:
        lines.append(f"  Summary: {_ascii_safe(summary)}")

    return "\n".join(lines)
