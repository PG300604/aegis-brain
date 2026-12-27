from pathlib import Path
from typing import Dict, Optional
from .config import get_current_mode
from .db import get_connection, init_db, record_decision, record_session
from .governor import generate_active_context


def seed_initial_knowledge() -> None:
    """Seed privacy-safe baseline onboarding memory without any personal PRs or repos."""
    init_db()
    if get_current_mode() == "private":
        return

    with get_connection() as conn:
        existing = conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]
        if existing > 0:
            return

    record_decision(
        category="CODE_DOCTRINE",
        title="Karpathy Simplicity & Surgical Edits",
        decision="Keep changes minimal, standard-library first, and verified via tests without speculative wrappers.",
        rationale="Default AegisBrain engineering baseline for reliable multi-agent delivery.",
        tags=["aegis", "simplicity", "baseline"],
    )

    record_decision(
        category="INFRASTRUCTURE",
        title="Local-First Neural Memory Initialized",
        decision="SQLite WAL + FTS5 memory bus initialized locally; no telemetry or personal data leaves this machine.",
        rationale="Ensures sub-50ms recall and strict user privacy across workspaces.",
        tags=["aegis", "privacy", "sqlite", "fts5"],
    )


def purge_author_seed_data() -> Dict[str, int]:
    """Remove legacy author-seeded personal PRs and decisions from local brain.db.

    Only removes the exact historical seed entries accidentally shipped in <= v2.5.0;
    never deletes user-created decisions or other tracked repositories.
    """
    init_db()
    removed_prs = 0
    removed_decisions = 0
    removed_alerts = 0

    legacy_titles = (
        "OTel GenAI Request Attributes & Low Cardinality",
        "Backward-Compatible ChatOptions Extensions",
        "Dedicated Open Source Development Drive",
        "AegisBrain Open-Source Marketing & Star Growth Playbook",
        "Show HN and Reddit r/LocalLLaMA Viral Positioning",
    )

    with get_connection() as conn:
        cur_pr = conn.execute(
            "DELETE FROM tracked_prs WHERE repo = ? AND pr_number = ?",
            ("spring-projects/spring-ai", 7308),
        )
        removed_prs = cur_pr.rowcount or 0

        placeholders = ",".join("?" for _ in legacy_titles)
        cur_dec = conn.execute(
            f"DELETE FROM decisions WHERE title IN ({placeholders})",
            legacy_titles,
        )
        removed_decisions = cur_dec.rowcount or 0

        cur_alerts = conn.execute(
            "DELETE FROM proactive_alerts WHERE message LIKE ?",
            ("%spring-projects/spring-ai#7308%",),
        )
        removed_alerts = cur_alerts.rowcount or 0

    return {
        "removed_prs": removed_prs,
        "removed_decisions": removed_decisions,
        "removed_alerts": removed_alerts,
    }


def bootstrap_agent_session(agent_name: str, workspace_path: Optional[Path] = None) -> str:
    """Entry point called by any agent CLI (Antigravity, Hermes, OpenCode).

    Generates the ultra-compact active context, records the session, and returns
    the markdown prompt block.
    """
    path = workspace_path or Path.cwd()
    context = generate_active_context(path)

    if get_current_mode() == "public":
        import uuid
        session_id = f"{agent_name}-{uuid.uuid4().hex[:8]}"
        record_session(
            session_id=session_id,
            agent_name=agent_name,
            workspace_path=str(path),
            summary=f"Bootstrapped in {path.name}",
        )

    return context
