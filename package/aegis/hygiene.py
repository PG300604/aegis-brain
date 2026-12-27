"""AegisBrain Automatic Hygiene, Graph Pruning & Refresh Engine.

Prevents daily-driver database bloat, stale AST graph pollution, and
redundant snapshot/log accumulation while preserving active decisions,
tracked PRs, configs, and recent restore points.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import get_aegis_dir, get_db_path
from .db import init_db
from .snapshot import get_snapshots_dir, list_snapshots

REFRESH_INTERVAL_SECONDS = 24 * 3600

POLLUTED_GRAPH_PARTS = frozenset({
    "node_modules", ".next", ".git", "__pycache__", "dist", "build",
    ".venv", "venv", ".pytest_cache", ".gemini", ".system_generated",
    ".turbo", ".nuxt", ".svelte-kit", ".cache", "coverage", "target",
})

PROTECTED_ROOT_FILES = frozenset({
    "brain.db", "brain.db-wal", "brain.db-shm",
    "config.json", "remote.json", "governance.json", "taste.json",
    "mode.txt", "execution_mode.txt", "ACTIVE_CONTEXT.md",
    "update_check.json", "skill_sync_state.json", "skill_sync_cache.json",
    "hygiene_state.json", "aegis-daemon.cmd", "daemon.log",
})


def _get_hygiene_state_path() -> Path:
    return get_aegis_dir() / "hygiene_state.json"


def get_hygiene_state() -> Dict[str, Any]:
    p = _get_hygiene_state_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"last_refresh_ts": 0.0, "last_refresh_at": None, "last_report": {}}


def is_refresh_due(interval_seconds: int = REFRESH_INTERVAL_SECONDS) -> bool:
    state = get_hygiene_state()
    return (time.time() - float(state.get("last_refresh_ts", 0.0))) >= interval_seconds


def _is_polluted_path(file_path: str) -> bool:
    parts = {part for part in str(file_path or "").replace("\\", "/").split("/") if part}
    return bool(parts & POLLUTED_GRAPH_PARTS)


def _prune_graph_tables(conn: sqlite3.Connection, workspace_path: Optional[Path] = None, dry_run: bool = False) -> Dict[str, int]:
    """Remove polluted build/vendor AST nodes and orphaned edges from brain.db."""
    removed_nodes = 0
    removed_edges = 0
    cols = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "graph_nodes" not in cols:
        return {"removed_nodes": 0, "removed_edges": 0}

    rows = conn.execute("SELECT id, file_path FROM graph_nodes").fetchall()
    stale_ids: List[str] = []
    ws_root = workspace_path.resolve() if workspace_path and workspace_path.exists() else None
    for node_id, fpath in rows:
        if _is_polluted_path(fpath):
            stale_ids.append(node_id)
        elif ws_root is not None and fpath:
            candidate = ws_root / fpath
            if not candidate.exists():
                stale_ids.append(node_id)

    if stale_ids and not dry_run:
        for idx in range(0, len(stale_ids), 400):
            batch = stale_ids[idx : idx + 400]
            placeholders = ",".join("?" for _ in batch)
            conn.execute(f"DELETE FROM graph_nodes WHERE id IN ({placeholders})", batch)
    removed_nodes = len(stale_ids)

    if "graph_edges" in cols:
        if not dry_run and removed_nodes > 0:
            cur = conn.execute(
                """
                DELETE FROM graph_edges
                WHERE (source LIKE 'file:%' OR source LIKE 'func:%' OR source LIKE 'class:%')
                  AND source NOT IN (SELECT id FROM graph_nodes)
                """
            )
            removed_edges = cur.rowcount or 0
        elif dry_run and stale_ids:
            removed_edges = len(stale_ids)

    return {"removed_nodes": removed_nodes, "removed_edges": removed_edges}


def _prune_db_history(conn: sqlite3.Connection, dry_run: bool = False) -> Dict[str, int]:
    """Keep bounded history for alerts, inbox, sessions, confidence telemetry, and duplicate decisions."""
    pruned: Dict[str, int] = {}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    retention_queries = [
        ("proactive_alerts", "acknowledged = 1 AND created_at < datetime('now', '-7 days')"),
        ("telegram_inbox", "status = 'processed' AND created_at < datetime('now', '-7 days')"),
        ("sessions", "id NOT IN (SELECT id FROM sessions ORDER BY id DESC LIMIT 100)"),
        ("agent_confidence", "id NOT IN (SELECT id FROM agent_confidence ORDER BY id DESC LIMIT 500)"),
        ("tool_fallbacks", "id NOT IN (SELECT id FROM tool_fallbacks ORDER BY id DESC LIMIT 200)"),
    ]
    for tbl, where_clause in retention_queries:
        if tbl not in tables:
            continue
        try:
            cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE {where_clause}").fetchone()[0]
            pruned[tbl] = int(cnt or 0)
            if cnt and not dry_run:
                conn.execute(f"DELETE FROM {tbl} WHERE {where_clause}")
        except Exception:
            pruned[tbl] = 0

    if "decisions" in tables:
        dup_sql = """
            id NOT IN (
                SELECT MAX(id) FROM decisions GROUP BY category, title, decision
            )
        """
        try:
            cnt = conn.execute(f"SELECT COUNT(*) FROM decisions WHERE {dup_sql}").fetchone()[0]
            pruned["duplicate_decisions"] = int(cnt or 0)
            if cnt and not dry_run:
                conn.execute(f"DELETE FROM decisions WHERE {dup_sql}")
        except Exception:
            pruned["duplicate_decisions"] = 0

    return pruned


def _prune_old_snapshots(keep: int = 15, dry_run: bool = False) -> int:
    """Delete excess old snapshot directories while retaining the newest `keep` restore points."""
    keep = max(3, int(keep))
    snaps = list_snapshots()
    snap_root = get_snapshots_dir()
    removed = 0

    to_delete = snaps[keep:]
    for s in to_delete:
        sid = s.get("snapshot_id")
        if not sid:
            continue
        p = snap_root / sid
        if p.exists() and p.is_dir():
            removed += 1
            if not dry_run:
                shutil.rmtree(p, ignore_errors=True)

    # Remove empty/corrupted snapshot subdirectories without manifest.json
    if snap_root.exists():
        for d in snap_root.iterdir():
            if d.is_dir() and not (d / "manifest.json").exists():
                removed += 1
                if not dry_run:
                    shutil.rmtree(d, ignore_errors=True)

    return removed


def _clean_redundant_aegis_files(dry_run: bool = False, max_log_bytes: int = 2 * 1024 * 1024) -> Dict[str, Any]:
    """Delete zero-byte/temp junk files in ~/.aegis-brain and cap daemon.log size."""
    aegis_dir = get_aegis_dir()
    removed_files: List[str] = []
    truncated_log = False

    if aegis_dir.exists():
        for entry in aegis_dir.iterdir():
            if not entry.is_file():
                continue
            name = entry.name
            if name in PROTECTED_ROOT_FILES:
                continue
            is_temp_ext = entry.suffix.lower() in (".tmp", ".bak", ".lock")
            is_empty_orphan = entry.stat().st_size == 0
            if is_temp_ext or is_empty_orphan:
                removed_files.append(name)
                if not dry_run:
                    try:
                        entry.unlink()
                    except Exception:
                        pass

        log_path = aegis_dir / "daemon.log"
        if log_path.exists() and log_path.is_file() and log_path.stat().st_size > max_log_bytes:
            truncated_log = True
            if not dry_run:
                try:
                    tail_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-1000:]
                    log_path.write_text("\n".join(tail_lines) + "\n", encoding="utf-8")
                except Exception:
                    pass

    return {"removed_files": removed_files, "truncated_log": truncated_log}


def _dedupe_mistake_ledger(max_entries: int = 100, dry_run: bool = False) -> int:
    """Deduplicate identical recurring entries in MistakeLedger and cap total size."""
    try:
        from .truth_seeking import MistakeLedger
        ledger = MistakeLedger()
        entries = ledger._load_entries()
        seen = set()
        unique = []
        for e in entries:
            key = (e.task.strip().lower(), e.mistake_description.strip().lower())
            if key in seen:
                continue
            seen.add(key)
            unique.append(e)
        unique = unique[:max_entries]
        removed = max(0, len(entries) - len(unique))
        if removed > 0 and not dry_run:
            ledger._save_entries(unique)
        return removed
    except Exception:
        return 0


def refresh_and_prune_brain(
    workspace_path: Optional[Path] = None,
    keep_snapshots: int = 15,
    reindex_workspace: bool = False,
    dry_run: bool = False,
    vacuum: bool = True,
) -> Dict[str, Any]:
    """Perform complete non-destructive hygiene, graph pruning, and SQLite compaction."""
    init_db()
    db_path = get_db_path()
    size_before = db_path.stat().st_size if db_path.exists() else 0

    with sqlite3.connect(str(db_path), timeout=10.0) as conn:
        graph_stats = _prune_graph_tables(conn, workspace_path=workspace_path, dry_run=dry_run)
        db_pruned = _prune_db_history(conn, dry_run=dry_run)
        conn.commit()
        if not dry_run and vacuum:
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                conn.execute("VACUUM")
            except Exception:
                pass

    if not dry_run and reindex_workspace and workspace_path and Path(workspace_path).exists():
        try:
            from .code_graph import CodebaseGraph
            CodebaseGraph(Path(workspace_path)).index_workspace(max_files=400)
        except Exception:
            pass

    snapshots_removed = _prune_old_snapshots(keep=keep_snapshots, dry_run=dry_run)
    file_cleanup = _clean_redundant_aegis_files(dry_run=dry_run)
    mistakes_deduped = _dedupe_mistake_ledger(dry_run=dry_run)
    size_after = db_path.stat().st_size if db_path.exists() else 0

    report: Dict[str, Any] = {
        "dry_run": dry_run,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "db_bytes_before": size_before,
        "db_bytes_after": size_after,
        "db_bytes_saved": max(0, size_before - size_after),
        "graph_nodes_removed": graph_stats["removed_nodes"],
        "graph_edges_removed": graph_stats["removed_edges"],
        "db_rows_pruned": db_pruned,
        "snapshots_removed": snapshots_removed,
        "snapshots_kept": min(len(list_snapshots()), max(3, int(keep_snapshots))),
        "orphan_files_removed": file_cleanup["removed_files"],
        "log_truncated": file_cleanup["truncated_log"],
        "mistakes_deduped": mistakes_deduped,
    }

    if not dry_run:
        try:
            _get_hygiene_state_path().write_text(
                json.dumps(
                    {
                        "last_refresh_ts": time.time(),
                        "last_refresh_at": report["timestamp"],
                        "last_report": report,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

    return report


def format_refresh_report(report: Dict[str, Any]) -> str:
    mode = " [DRY-RUN]" if report.get("dry_run") else ""
    before_mb = report.get("db_bytes_before", 0) / (1024 * 1024)
    after_mb = report.get("db_bytes_after", 0) / (1024 * 1024)
    rows_total = sum(int(v) for v in (report.get("db_rows_pruned") or {}).values())
    lines = [
        f"AegisBrain Refresh & Hygiene Report{mode}",
        f"  brain.db size:        {before_mb:.2f} MB -> {after_mb:.2f} MB",
        f"  Stale Graph Nodes:    {report.get('graph_nodes_removed', 0)} removed",
        f"  Orphan Graph Edges:   {report.get('graph_edges_removed', 0)} removed",
        f"  Redundant DB Rows:    {rows_total} pruned",
        f"  Old Snapshots Pruned: {report.get('snapshots_removed', 0)} (kept {report.get('snapshots_kept', 0)})",
        f"  Orphan Temp Files:    {len(report.get('orphan_files_removed') or [])} removed",
        f"  Mistakes Deduplicated:{report.get('mistakes_deduped', 0)}",
    ]
    return "\n".join(lines)
