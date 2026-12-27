"""AegisBrain Session Close & Compaction Protocol ('Bye' Protocol).

Automates graceful session termination:
1. Takes a complete restore-point snapshot of agent configurations and prompt files.
2. Compresses the working context (ACTIVE_CONTEXT.md) into token-efficient form.
3. Records the session summary, milestones, and architectural decisions into brain.db.
4. Prepares the system for exit via '/exit' and 'exit'.
"""

import time
from pathlib import Path
from typing import Any, Dict, Optional
from .snapshot import create_snapshot
from .db import record_session, record_decision, init_db
from .governor import generate_active_context


def close_session(
    agent_name: str = "antigravity",
    summary: str = "",
    workspace_path: Optional[Path] = None,
    archive_reason: str = "session_bye_archive",
    keep_daemon: bool = False,
) -> Dict[str, Any]:
    """Final watchdog sweep, snapshot, compact context, archive session, and stop daemon to save RAM."""
    import os
    init_db()
    ts = int(time.time())
    session_id = f"session_{ts}"
    ws = workspace_path or Path.cwd()

    # 1. Final watchdog check on watched repos & tracked PRs before shutting down
    is_test = bool(os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("AEGIS_TEST_SANDBOX"))
    if not is_test:
        try:
            from .watchdog import sweep_tracked_prs, sweep_tracked_repos
            sweep_tracked_repos()
            sweep_tracked_prs()
        except Exception:
            pass

    # 2. Take restore-point snapshot
    snap = create_snapshot(name="session_end_snapshot", reason=archive_reason)

    # 2. Record session in brain.db
    session_summary = summary or f"Session completed at {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ts))}. Snapshot {snap['snapshot_id']} archived."
    record_session(
        session_id=session_id,
        agent_name=agent_name,
        workspace_path=str(ws),
        summary=session_summary,
    )

    # 3. If a specific summary was provided, also record as decision/milestone
    if summary:
        try:
            record_decision(
                category="SESSION",
                title=f"Session Summary ({time.strftime('%Y-%m-%d %H:%M', time.localtime(ts))})",
                decision=summary,
                rationale="Recorded via 'bye' session closing protocol.",
                tags=["session", "bye", "archive"],
                session_id=session_id,
            )
        except Exception:
            pass

    # 4. Compact and refresh ACTIVE_CONTEXT.md + periodic hygiene when due
    ctx = generate_active_context(ws)
    try:
        from .hygiene import is_refresh_due, refresh_and_prune_brain
        if is_refresh_due() and not is_test:
            refresh_and_prune_brain(workspace_path=ws, keep_snapshots=15, dry_run=False, vacuum=False)
    except Exception:
        pass
    ctx = generate_active_context(ws)

    # 5. Stop daemon & watchdog polling to save RAM/CPU until next `aegis hi` / session start
    daemon_stopped = False
    daemon_status_msg = "Kept running (--keep-daemon)" if keep_daemon else "Already stopped"
    if not keep_daemon:
        try:
            from .service import is_daemon_running, set_daemon_paused_by_bye, stop_daemon
            set_daemon_paused_by_bye(True)
            if not is_test and is_daemon_running():
                ok, daemon_status_msg = stop_daemon()
                daemon_stopped = ok
            else:
                daemon_stopped = True
                daemon_status_msg = "Paused & closed to save RAM until next 'aegis hi'"
        except Exception:
            pass

    return {
        "session_id": session_id,
        "snapshot": snap,
        "workspace": str(ws),
        "context_bytes": len(ctx),
        "daemon_stopped": daemon_stopped,
        "daemon_message": daemon_status_msg,
        "status": "archived",
    }


def format_session_close_display(result: Dict[str, Any]) -> str:
    """Format clean markdown / terminal display for session closure."""
    snap = result.get("snapshot", {})
    snap_id = snap.get("snapshot_id", "unknown")
    files_count = snap.get("file_count", 0)
    reason = snap.get("reason", "session_bye_archive")
    session_id = result.get("session_id", "unknown")
    daemon_msg = result.get("daemon_message", "Paused until next 'aegis hi'")

    divider = "─" * 72
    return f"""
{divider}
AegisBrain • Session Safely Closed & Archived
{divider}
• Snapshot ID:       {snap_id} ({files_count} files archived)
• Reason:            {reason}
• Neural DB:         Session {session_id} saved to brain.db
• Active Context:    Compacted & synced to ACTIVE_CONTEXT.md
• Daemon & Watchdog: {daemon_msg}

Ready for clean shutdown:
  1. Type '/exit' to exit Antigravity CLI.
  2. Type 'exit' to close terminal.
{divider}
""".strip()
