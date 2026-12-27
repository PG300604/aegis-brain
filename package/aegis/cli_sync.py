"""Cross-CLI directive and bundled skill synchronization for AegisBrain.

Keeps operating directives, memory hooks, and bundled skills synchronized across
all installed AI coding CLIs (Antigravity, Claude Code, OpenCode, Hermes, Codex,
Cursor, Windsurf, Aider, and Gemini CLI) on fresh install and `aegis update`.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

MARKER_START = "<!-- AEGIS_BRAIN_MINDSET_START -->"
MARKER_END = "<!-- AEGIS_BRAIN_MINDSET_END -->"

_BLOCK_PATTERN = re.compile(
    r"<!--\s*AEGIS_BRAIN_MINDSET_START\s*-->.*?<!--\s*AEGIS_BRAIN_MINDSET_END\s*-->",
    re.DOTALL,
)

ANTIGRAVITY_DIRECTIVE = """<!-- AEGIS_BRAIN_MINDSET_START -->
# AegisBrain & Antigravity CLI Operating Directives (Gemini Hydrogen/Helium Optimized)

## 1. Fast-Path vs. Orchestrated Path (Zero Clutter)
- **Fast-Path (1-2 simple steps, single command/lookup, typo or <=15-line fix, pure question):** Execute directly inline in the main agent (`run_command` / `edit_file` / `read_file`) — SKIP `update_steps`, SKIP `invoke_subagent`, SKIP worker CLI spawn.
- **Orchestrated Path (3+ distinct steps, multi-file feature, >15-line module/test):**
  1. Call `update_steps` first to lay out a crisp checklist and update statuses as steps complete.
  2. Main Agent (Tier 1 Boss) plans architecture, clarifies genuine forks (`(Recommended)` first), verifies facts directly, and signs off.
  3. Delegate parallel/independent steps via `invoke_subagent`.
  4. Subagents invoke Tier 3 Worker CLIs (`hermes chat -q "<prompt>" -Q --source tool`, `opencode run --archived --auto "<prompt>"`, or `ollama run qwen2.5-coder:7b`) via `run_command` for token-visible execution.
  5. Audit via `aegis pipeline "<target>"` and run real tests before reporting done.

## 2. Karpathy Simplicity & 4-Gate Quality Verification
- Touch only relevant lines; zero speculative wrappers; prefer stdlib and existing helpers.
- Block `shell=True`, XSS/SSRF/CSRF, unvalidated input, and secret leaks; verify with `aegis pipeline "<target>"` and tests.

## 3. AegisBrain Memory & Lifecycle Hooks (Lightweight)
- **Greeting (`hi` / `hello`)**: Run `aegis briefing` once; if `[UPDATE AVAILABLE]` appears, ask the user before running `aegis update`.
- **Recall & Graph**: Use `aegis recall "<topic>"`, `aegis mistakes recall "<topic>"`, `aegis bootstrap` (<=400 tokens), and `aegis graph --query <symbol>` on demand.
- **Compaction Grounding**: After `<CONTEXT_SUMMARY>`, the user's latest prompt is ground truth.
- **Safety & Exit**: Run `aegis snapshot create` before mutating configs; run `aegis bye --summary "<summary>"` on exit.
<!-- AEGIS_BRAIN_MINDSET_END -->"""

CLAUDE_DIRECTIVE = """<!-- AEGIS_BRAIN_MINDSET_START -->
# AegisBrain Operating Directives (Claude Code)

## 1. Fast-Path vs. Orchestrated Path
- **Fast-Path (1-2 simple steps, single lookup, typo or <=15-line fix, pure question):** Execute directly inline without subagent or worker CLI spawn.
- **Orchestrated Path (3+ distinct steps, multi-file feature, >15-line module/test):** Plan architecture and clarify genuine forks (`(Recommended)` first) -> delegate parallel work to subagents -> offload heavy generation (>15 lines) to Tier 3 Worker CLIs (`hermes chat -q "<prompt>" -Q --source tool`, `opencode run --archived --auto "<prompt>"`, or `ollama run qwen2.5-coder:7b`) -> verify via `aegis pipeline "<target>"` and tests.

## 2. Karpathy Simplicity & 4-Gate Quality Verification
- Minimum code that solves the problem; zero speculative abstractions; stdlib first.
- Block `shell=True`, XSS/SSRF/CSRF, unvalidated input, and secret leaks.

## 3. AegisBrain Memory & Lifecycle Hooks
- **Session Start / Greeting (`hi` / `hello`)**: Run `aegis briefing`; if `[UPDATE AVAILABLE]` appears, ask before running `aegis update`.
- **Recall & Graph**: Use `aegis recall "<topic>"`, `aegis mistakes recall "<topic>"`, `aegis bootstrap` (<=400 tokens), and `aegis graph --query <symbol>` on demand.
- **Safety & Exit**: Run `aegis snapshot create` before major config edits (rollback via `aegis restore`); run `aegis bye --summary "<summary>"` on exit.
<!-- AEGIS_BRAIN_MINDSET_END -->"""

UNIVERSAL_AGENT_DIRECTIVE = """<!-- AEGIS_BRAIN_MINDSET_START -->
# AegisBrain Universal Agent Directives

## 1. Fast-Path vs. Orchestrated Path
- **Fast-Path (1-2 simple steps, single lookup, typo or <=15-line fix, pure question):** Execute directly inline without spawning extra agents or workers.
- **Orchestrated Path (3+ distinct steps, multi-file feature, >15-line module/test):** Plan architecture cleanly -> delegate or offload heavy generation (>15 lines) to local worker CLIs (`hermes chat -q "<prompt>" -Q --source tool`, `opencode run --archived --auto "<prompt>"`, or `ollama run qwen2.5-coder:7b`) -> verify with `aegis pipeline "<target>"` and tests.

## 2. Karpathy Simplicity & 4-Gate Quality Verification
- Change only what is requested; zero speculative abstractions; prefer stdlib and existing helpers.
- Block `shell=True`, XSS/SSRF/CSRF, unvalidated input, and hardcoded secrets.

## 3. AegisBrain Memory & Lifecycle Hooks
- **Greeting (`hi` / `hello`)**: Run `aegis briefing`; if `[UPDATE AVAILABLE]` appears, ask before running `aegis update`.
- **Recall & Graph**: Use `aegis recall "<topic>"`, `aegis mistakes recall "<topic>"`, `aegis bootstrap` (<=400 tokens), and `aegis graph --query <symbol>` on demand.
- **Safety & Exit**: Run `aegis snapshot create` before mutating configs; run `aegis bye --summary "<summary>"` on exit.
<!-- AEGIS_BRAIN_MINDSET_END -->"""


def _which_any(names: Iterable[str]) -> Optional[str]:
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _resolve_hermes_dirs(home: Path, using_real_home: bool) -> Tuple[List[Path], List[Path]]:
    home_hermes = home / ".hermes"
    local_appdata = os.environ.get("LOCALAPPDATA") if using_real_home else None
    local_hermes = Path(local_appdata) / "hermes" if local_appdata else home / "AppData" / "Local" / "hermes"

    skill_dirs: List[Path] = []
    if local_hermes.exists():
        skill_dirs.append(local_hermes / "skills")
    if home_hermes.exists():
        skill_dirs.append(home_hermes / "skills")

    if not skill_dirs:
        if os.name == "nt" or local_appdata:
            skill_dirs.append(local_hermes / "skills")
        else:
            skill_dirs.append(home_hermes / "skills")

    markers = [local_hermes, home_hermes, local_hermes / "skills", home_hermes / "skills"]
    return skill_dirs, markers


def _unique_existing(paths: Iterable[Path]) -> List[Path]:
    seen: set[Path] = set()
    existing: List[Path] = []
    for path in paths:
        if path not in seen and path.exists():
            seen.add(path)
            existing.append(path)
    return existing


def detect_installed_clis(home_dir: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Detect installed AI coding CLIs by binary presence and config directories."""
    home = (home_dir or Path.home()).expanduser()
    try:
        using_real_home = home_dir is None or home.resolve() == Path.home().resolve()
    except OSError:
        using_real_home = home_dir is None

    hermes_skills, hermes_markers = _resolve_hermes_dirs(home, using_real_home)

    def _has_non_aegis_content(path: Path) -> bool:
        if not path.is_file():
            return False
        text = _BLOCK_PATTERN.sub("", path.read_text(encoding="utf-8", errors="replace")).strip()
        return bool(text)

    ag_markers = [
        home / ".gemini" / "config",
        home / ".gemini" / "antigravity",
        home / ".gemini" / "antigravity-cli",
    ]
    ag_present = bool(_which_any(("antigravity", "agy")) or _unique_existing(ag_markers))
    gemini_md = home / ".gemini" / "GEMINI.md"
    gemini_cli_markers = [
        home / ".gemini" / "skills",
        home / ".gemini" / "settings.json",
    ]
    if not ag_present or _has_non_aegis_content(gemini_md):
        gemini_cli_markers.insert(0, gemini_md)

    specs: List[Tuple[str, Tuple[str, ...], List[Path], List[Path], List[Path], str, bool]] = [
        (
            "antigravity",
            ("antigravity", "agy"),
            [
                home / ".gemini" / "config" / "GEMINI.md",
                gemini_md,
                home / ".gemini" / "antigravity-cli" / "knowledge" / "aegis_mindset.md",
            ],
            [
                home / ".gemini" / "config" / "skills",
                home / ".gemini" / "antigravity" / "skills",
            ],
            ag_markers,
            ANTIGRAVITY_DIRECTIVE,
            True,
        ),
        (
            "claude",
            ("claude",),
            [home / ".claude" / "CLAUDE.md"],
            [home / ".claude" / "skills"],
            [home / ".claude"],
            CLAUDE_DIRECTIVE,
            False,
        ),
        (
            "opencode",
            ("opencode",),
            [home / ".config" / "opencode" / "AGENTS.md"],
            [home / ".config" / "opencode" / "skills"],
            [home / ".config" / "opencode"],
            UNIVERSAL_AGENT_DIRECTIVE,
            False,
        ),
        (
            "hermes",
            ("hermes",),
            [],
            hermes_skills,
            hermes_markers,
            UNIVERSAL_AGENT_DIRECTIVE,
            False,
        ),
        (
            "codex",
            ("codex",),
            [home / ".codex" / "instructions.md"],
            [home / ".codex" / "skills"],
            [home / ".codex"],
            UNIVERSAL_AGENT_DIRECTIVE,
            False,
        ),
        (
            "cursor",
            ("cursor",),
            [home / ".cursorrules"],
            [home / ".cursor" / "skills"],
            [home / ".cursorrules", home / ".cursor"],
            UNIVERSAL_AGENT_DIRECTIVE,
            False,
        ),
        (
            "windsurf",
            ("windsurf",),
            [home / ".windsurfrules"],
            [home / ".codeium" / "windsurf" / "skills"],
            [home / ".windsurfrules", home / ".codeium" / "windsurf"],
            UNIVERSAL_AGENT_DIRECTIVE,
            False,
        ),
        (
            "aider",
            ("aider",),
            [home / ".aider" / "conventions.md"],
            [],
            [home / ".aider", home / ".aider.conf.yml"],
            UNIVERSAL_AGENT_DIRECTIVE,
            False,
        ),
        (
            "gemini_cli",
            ("gemini",),
            [gemini_md],
            [home / ".gemini" / "skills"],
            gemini_cli_markers,
            UNIVERSAL_AGENT_DIRECTIVE,
            False,
        ),
    ]

    results: Dict[str, Dict[str, Any]] = {}
    for name, bins, directive_paths, skill_dirs, markers, directive, prepend in specs:
        binary = _which_any(bins)
        if name == "gemini_cli":
            check_paths = [*markers, *skill_dirs]
        elif name == "antigravity":
            check_paths = [*markers, *(p for p in directive_paths if p != gemini_md), *skill_dirs]
        else:
            check_paths = [*markers, *directive_paths, *skill_dirs]
        detected_paths = _unique_existing(check_paths)
        results[name] = {
            "installed": bool(binary or detected_paths),
            "binary": binary,
            "directive_paths": directive_paths,
            "skill_dirs": skill_dirs,
            "detected_paths": detected_paths,
            "directive": directive,
            "prepend": prepend,
        }
    return results


def upsert_directive_block(target_path: Path, block: str, prepend: bool = False) -> bool:
    """Safely insert or replace ONLY the AegisBrain mindset block in `target_path`.

    Preserves all surrounding user rules and project directives. Returns True
    if `target_path` was created or modified, False if already up-to-date.
    """
    clean_block = block.strip()
    target_path.parent.mkdir(parents=True, exist_ok=True)

    if target_path.exists():
        content = target_path.read_text(encoding="utf-8", errors="replace")
        if _BLOCK_PATTERN.search(content):
            updated = _BLOCK_PATTERN.sub(lambda _: clean_block, content, count=1)
        elif not content.strip():
            updated = clean_block + "\n"
        elif prepend:
            updated = clean_block + "\n\n" + content.lstrip()
        else:
            updated = content.rstrip() + "\n\n" + clean_block + "\n"

        if updated == content:
            return False
        target_path.write_text(updated, encoding="utf-8")
        return True

    target_path.write_text(clean_block + "\n", encoding="utf-8")
    return True


def _resolve_skills_root(skills_root: Optional[Path]) -> Optional[Path]:
    if skills_root is not None:
        return skills_root if skills_root.is_dir() else None

    here = Path(__file__).resolve()
    candidates = [
        here.parent / "skills",
        here.parent.parent / "skills",
        here.parent.parent.parent / "skills",
    ]
    for candidate in candidates:
        if candidate.is_dir() and any(
            (child / "SKILL.md").is_file() for child in candidate.iterdir() if child.is_dir()
        ):
            return candidate
    return None


def _copy_skill_tree(src_skill_dir: Path, dest_skill_dir: Path) -> bool:
    """Copy a bundled skill directory into `dest_skill_dir`, returning True if changed."""
    changed = False
    for src_file in sorted(src_skill_dir.rglob("*")):
        if not src_file.is_file():
            continue
        if "__pycache__" in src_file.parts or src_file.suffix == ".pyc":
            continue
        rel = src_file.relative_to(src_skill_dir)
        dest_file = dest_skill_dir / rel
        dest_file.parent.mkdir(parents=True, exist_ok=True)
        payload = src_file.read_bytes()
        if dest_file.exists():
            try:
                if dest_file.read_bytes() == payload:
                    continue
            except OSError:
                pass
        dest_file.write_bytes(payload)
        changed = True
    return changed


def _filter_antigravity_targets(
    home: Path,
    info: Dict[str, Any],
    create_missing_configs: bool,
) -> Tuple[List[Path], List[Path]]:
    if create_missing_configs:
        return info["directive_paths"], info["skill_dirs"]

    gemini_dir = home / ".gemini"
    config_dir = gemini_dir / "config"
    ag_dir = gemini_dir / "antigravity"
    ag_cli_dir = gemini_dir / "antigravity-cli"
    any_sub_exists = config_dir.exists() or ag_dir.exists() or ag_cli_dir.exists()

    directives: List[Path] = []
    for path in info["directive_paths"]:
        if path.parent == config_dir and (config_dir.exists() or not any_sub_exists):
            directives.append(path)
        elif path.parent == gemini_dir and (gemini_dir.exists() or not any_sub_exists):
            directives.append(path)
        elif ag_cli_dir in path.parents and ag_cli_dir.exists():
            directives.append(path)

    skills: List[Path] = []
    for sdir in info["skill_dirs"]:
        if sdir.parent == config_dir and (config_dir.exists() or not any_sub_exists):
            skills.append(sdir)
        elif sdir.parent == ag_dir and ag_dir.exists():
            skills.append(sdir)

    return directives, skills


def _filter_hermes_skills(info: Dict[str, Any], create_missing_configs: bool) -> List[Path]:
    if create_missing_configs:
        return info["skill_dirs"]
    existing_parents = [sdir for sdir in info["skill_dirs"] if sdir.parent.exists()]
    return existing_parents if existing_parents else info["skill_dirs"][:1]


def sync_all_cli_agents(
    home_dir: Optional[Path] = None,
    skills_root: Optional[Path] = None,
    configure_directives: bool = True,
    create_missing_configs: bool = False,
) -> Dict[str, Any]:
    """Synchronize AegisBrain directives and bundled skills across installed AI CLIs.

    Skips undetected CLIs unless `create_missing_configs=True`, preventing unwanted
    empty dotdirs. Returns `{"detected", "synced_directives", "synced_skills", "skipped"}`.
    """
    home = (home_dir or Path.home()).expanduser()
    resolved_skills_root = _resolve_skills_root(skills_root)
    bundled_skills: List[Path] = []
    if resolved_skills_root is not None:
        bundled_skills = [
            child
            for child in sorted(resolved_skills_root.iterdir())
            if child.is_dir() and (child / "SKILL.md").is_file()
        ]

    cli_map = detect_installed_clis(home_dir=home)
    detected: List[str] = []
    synced_directives: List[str] = []
    synced_skills: List[str] = []
    skipped: List[str] = []
    written_directives: set[Path] = set()
    written_skill_dirs: set[Path] = set()

    for cli_name, info in cli_map.items():
        if info["installed"]:
            detected.append(cli_name)
        elif not create_missing_configs:
            skipped.append(cli_name)
            continue

        if cli_name == "antigravity":
            directive_targets, skill_targets = _filter_antigravity_targets(
                home, info, create_missing_configs
            )
        elif cli_name == "hermes":
            directive_targets = info["directive_paths"]
            skill_targets = _filter_hermes_skills(info, create_missing_configs)
        else:
            directive_targets = info["directive_paths"]
            skill_targets = info["skill_dirs"]

        if configure_directives:
            for dpath in directive_targets:
                resolved_dpath = dpath.resolve()
                if resolved_dpath in written_directives:
                    continue
                written_directives.add(resolved_dpath)
                if upsert_directive_block(dpath, info["directive"], prepend=info["prepend"]):
                    synced_directives.append(str(dpath))

        for sdir in skill_targets:
            resolved_sdir = sdir.resolve()
            if resolved_sdir in written_skill_dirs:
                continue
            written_skill_dirs.add(resolved_sdir)
            for src_skill_dir in bundled_skills:
                dest_skill_dir = sdir / src_skill_dir.name
                if _copy_skill_tree(src_skill_dir, dest_skill_dir):
                    synced_skills.append(str(dest_skill_dir / "SKILL.md"))

    return {
        "detected": detected,
        "synced_directives": synced_directives,
        "synced_skills": synced_skills,
        "skipped": skipped,
    }


__all__ = [
    "ANTIGRAVITY_DIRECTIVE",
    "CLAUDE_DIRECTIVE",
    "UNIVERSAL_AGENT_DIRECTIVE",
    "detect_installed_clis",
    "upsert_directive_block",
    "sync_all_cli_agents",
]
