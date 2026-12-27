---
name: aegis
description: "Universal local neural memory bus, snapshot restore points, 4-stage quality gates pipeline, lightweight web browser, and live transparent agent orchestrator for Antigravity, Claude Code, Codex, Cursor, Windsurf, and OpenCode."
tools: [claude-code, codex, gemini-cli, antigravity, hermes, cursor, opencode, aider]
category: memory
risk: safe
tags: [agent-memory, snapshot-restore, quality-gates, gitguardian, unslop, lightweight-browser, fts5, sqlite, prompt-caching, open-higgsfield, instant-recall, caffeinate, remote-whatsapp]
---

# AegisBrain Universal Controller Skill

AegisBrain provides deterministic workspace memory, automated snapshot restore points, 4-stage post-processing quality gates, lightweight browser research, active context compiling ($\le 400$ tokens), wake-lock caffeinate, WhatsApp remote agent bridge, and skill proxying for all major autonomous AI coding agents:
- **Google Antigravity CLI**
- **Anthropic Claude Code**
- **OpenAI Codex CLI**
- **Nous Research Hermes Agent**
- **Cursor / Windsurf / Continue / Cline**
- **OpenCode CLI & Aider**

## Slash Commands & CLI Reference

Whenever invoked via `/aegis` or asked to operate in an AegisBrain-managed workspace:

| Command | Action | Output / Behavior |
|---|---|---|
| `/aegis recall [q]` | **Instant memory recall** | Sub-second recall of recent tasks, workflows, or FTS5 keyword match |
| `/aegis search <q>` | Query memory bus | Sub-millisecond SQLite FTS5 search across architectural records |
| `/aegis briefing` (or `hi`) | **Greeting & Offline Sync** | Greet user, check tracked PR reviews/alerts, and steer next actions |
| `/aegis optimize <task>` | **Proactive Arsenal Skills** | Recommend and activate highest-scoring Arsenal skills and web search vectors |
| `/aegis snapshot [create/list]` | **Restore Point Safety** | Captures snapshot of agent configs, prompts, and rules before mutations |
| `/aegis restore [id]` | **Rollback System** | Reverts agent configs, prompts, and rules back to previous restore point |
| `/aegis browse <url>` | **Lightweight Browser** | Distills web pages into token-efficient, ad-free Markdown (< 1,500 tokens) |
| `/aegis research <q>` | **Deep Research & Scout** | Explores web + scrapes matching Arsenal skills for domain gaps |
| `/aegis align <task>` | **Concept Education & Grill-Me**| Archify architectural blueprints, curated video links & Matt Pocock interview |
| `/aegis pipeline <target>` | **4-Stage Quality Gates** | Unslop/TurnItOut -> Security Audit -> GitGuardian Secrets -> Sandbox Test |
| `/aegis dashboard [--open/--tui]` | **Web GUI & Benchmarks** | Dark-mode Web GUI on `http://127.0.0.1:8765/dashboard` or ANSI terminal TUI |
| `/aegis feedback <comment>` | **Continuous Evolution** | Persists user critique, ratings, and suggestions to drive future model evolution |
| `/aegis ceo <idea>` | **YC CEO Stress-Test** | Evaluates hair-on-fire pain, inflection, moat, fatal failure modes & 24h MVP |
| `/aegis challenge <target>` | **Anti-Sycophancy Audit** | Devil's advocate audit: flags false passes, NTFS path bugs, unverified claims |
| `/aegis mistakes [recall/list]`| **Mistake Ledger & Traps** | Pre-flight error recall preventing repeat mistakes across workspaces |
| `/aegis caffeinate [on/off]` | Anti-sleep wake-lock | Prevents PC sleep during long agent workflows (`--display` optional) |
| `/aegis remote start` | WhatsApp remote session | Activates Caffeinate, ensures daemon runs, and pings WhatsApp/Telegram |
| `/aegis update` | **GitHub Auto-Update** | Check GitHub for newer releases or upgrade while preserving `brain.db` |
| `/aegis privacy clean` | **Privacy Hygiene** | Scrub any legacy author-seeded PRs or decisions from local `brain.db` |
| `/aegis bootstrap` | Compile workspace context | Generates `~/.aegis-brain/ACTIVE_CONTEXT.md` ($\le 400$ tokens) |
| `/aegis status` | Inspect system health | Daemon state, autostart runner, Caffeinate state, tracked PRs, recorded decisions |
| `/aegis decision` | Record technical decision | Persists decision, rationale, and tags to SQLite WAL index |
| `/aegis mode [public/private]`| Ephemeral stealth mode | `private` = zero-disk logging; `public` = persistent WAL storage |
| `/aegis graph --query <q>` | AST Code Graph | Locates symbols, callers, and dependencies via AST without file dumping |

---

## Autonomous Agent Operational Directives

### 1. Mandatory Restore Point Safety
- Before mutating major system configurations, rules, or system files, verify or create a restore point: `aegis snapshot create --reason "pre-change"`.
- If an agent configuration or prompt modification creates unwanted side-effects, rollback cleanly with: `aegis restore [snapshot_id]`.

### 2. Autonomous Ingestion & Lightweight Browser
- Assess required domain skills. If missing, query `aegis research "<query>"` to locate or scrape required skills.
- Use `aegis browse "<url>"` for dense, token-efficient extraction from GitHub, Stack Overflow, Reddit, and documentation without rendering bloat.

### 3. Interactive Alignment & Concept Education
- If the task is underspecified or exploring unfamiliar technologies, run `aegis align "<task>"`.
- Review the generated Archify architectural blueprint and educational video links.
- Answer Matt Pocock's 3-question diagnostic interview to lock deliverables, constraints, and error boundaries before writing code.

### 4. Manager-Worker Triage & Live Transparent Observer
- High-severity / confidential tasks are executed directly by the frontier Manager.
- Routine / boilerplate tasks can be drafted by local Workers, with strict Manager review.
- Companion Observer emits step-by-step progress micro-updates (`[Aegis Observer] 🔍 Step 1/5...`) so the user can steer or comment early.

### 5. Multi-Choice Aesthetic & Layout Dials
- For frontend/UI tasks, present the user with interactive layout & style options (UI-UX Pro Max, Impeccable, Taste, Modern, Cyberpunk, Neo-brutalism, Minimalist) before scaffolding components.

### 6. Mandatory 4-Stage Post-Processing Quality Gates
Every generated output must pass:
1. `turnitout` / `unslop` / `deslop`: Remove conversational watermarks ("Certainly!", "Here is the code:"), filler disclaimers, and redundant comments.
2. `Red-Team & Cloudflare security audit`: Block `shell=True`, unsanitized `eval`, path traversals, and destructive disk commands.
3. `GitGuardian Secret Scanner`: Scan for API keys, tokens, and credentials. **Never allow secrets into Git commits.**
4. `Dual-Environment Verification`: Execute in ephemeral sandbox first -> verify on local workstation second -> push to Git third.

### 7. AST Graph Token Optimization
- Use `aegis graph --query <symbol>` for sub-millisecond symbol and dependency retrieval.
- Fall back to conventional full-file reads only if AST indexing fails.

### 8. Lightweight Autonomous Invocation Protocol
Keep turn overhead minimal — NEVER let pre-flight checks suppress Antigravity's native `update_steps` + `invoke_subagent` workflow:
- **Session Start / Greeting (`hi` / `hello`)**: Run `aegis briefing` once to sync alerts, see **What's New / Updated Features**, check **Auto-Updated Skills**, and detect `[UPDATE AVAILABLE]`.
- **Recall & Context**: Use `aegis recall "<q>"`, `aegis mistakes recall "<q>"`, `aegis bootstrap` (<=400 tokens), and `aegis graph --query <symbol>` on demand.
- **Safety & Quality**: Run `aegis snapshot create --reason "pre-change"` before major config mutations; run `aegis pipeline "<file>"` before finalizing code.

### 9. Fast-Path vs. Step-Based Subagent & Hermes/OpenCode Arbitrage
- **Fast-Path (`1-2` simple steps, single command/lookup, or `<= 15`-line surgical edit)**: Execute directly inline — skip `update_steps`, `invoke_subagent`, and worker CLI spawn overhead.
- **Orchestrated Path (`3+` steps or `> 15`-line feature/module/test tasks)**: Break into explicit steps (`update_steps`), plan architecture in the main agent, dispatch independent steps concurrently via `invoke_subagent`, and have subagents invoke `hermes chat -q "<prompt>" -Q --source tool` or `opencode run --archived --auto "<prompt>"` via `run_command` so execution & tokens remain visible.
- **GitHub Self-Update & Auto-Updated Skills**: Run `aegis update` to sync code + all detected CLIs (Antigravity, Claude Code, OpenCode, Hermes, Codex), and `aegis skills update` to auto-sync GitHub skills safely.
