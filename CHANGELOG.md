# Changelog

## [2.6.0] - 2026-12-27

### Security & Stability Hardening
- **Privacy Leak Remediation (`hooks.py`, `taste.py`, `remote.py`, `diagnostics.py`, `web/app/llms.txt`):** Removed hardcoded author PR tracking (`spring-projects/spring-ai#7308`), personal decisions, hardware fingerprints, hardcoded vault paths, and personal bot handles from default seeds; added `aegis privacy clean`.
- **Stored XSS Fix (`dashboard.py`):** HTML-escaped all dynamic snapshot, feedback, and fallback fields with `html.escape(..., quote=True)` and replaced inline JS string interpolation with `data-snap-id`.
- **SSRF Protection (`browser.py`, `hands.py`):** Enforced `http`/`https` schemes and blocked loopback, link-local/metadata (`169.254.169.254`), internal `.local`/`.internal`, non-canonical decimal/octal/hex/short IPv4 encodings (`127.1`, `2130706433`, `0177.0.0.1`), and private DNS resolutions.
- **CSRF, CORS & Input Validation (`server.py`):** Replaced prefix CORS checks with strict port/userinfo/scheme validation in `_is_local_origin()`, rejected cross-site `POST` origins with `403`, raised TCP `request_queue_size = 64` with clean `4xx` connection closure, bounded `Content-Length`, switched `/api/restore` to `parse_qs`, validated `/tracked_prs` (returning `400` instead of `500`), and added `X-Twilio-Signature` HMAC-SHA1 verification when configured.
- **Remote Auth Hardening (`remote.py`):** Removed hardcoded fallback PIN `"8765"`, added constant-time `hmac.compare_digest` with 5-attempt lockout, and enforced `allowed_numbers` checks on Telegram callbacks and poll answers.
- **Control/ANSI & Runtime Fixes (`governor.py`, `armory.py`, `db.py`, `confidence.py`, `watchdog.py`, `code_graph.py`):** Stripped ANSI CSI/control bytes from `sanitize_prompt_text()`, fixed false-positive `"format "` shell regex quarantining `unslop-master`, ensured idempotent DB initialization in `register_skill`/`project_skill`/`search_memories`, fixed missing `F821` imports (`Tuple`, `get_active_alerts`, `record_decision`, `wintypes`), and excluded `.next`/build artifacts from AST Graph indexing.
- **Web Dependencies (`web/package-lock.json`):** Resolved devDependency advisories (`cross-spawn`, `minimatch`) to `0` npm audit vulnerabilities.

### Features, Cross-CLI Sync & Token Optimization
- **GitHub Self-Updater & Auto-Updated Skills (`updater.py`, `skill_sync.py`, `watchdog.py`, `dashboard.py`):** Added `aegis update` (with `--check` and `--auto on|off`), automatic background GitHub update checks, and 4-gate security-vetted skill syncing (`aegis skills update`).
- **Cross-CLI Synchronization (`cli_sync.py`, `install.py`):** Added `aegis sync` and `aegis init` to synchronize Fast-Path/Orchestrated directives and skills across Antigravity, Gemini CLI (`~/.gemini/GEMINI.md`), Claude Code, OpenCode, Hermes, Codex, Cursor, Windsurf, and Aider while preserving user custom rules.
- **Session Start "What's New" (`briefing.py`):** Added `"What's New & Updated Features"` and auto-updated skill summaries to `aegis briefing` / `aegis hi`.
- **Fast-Path + Gemini Hydrogen/Helium Optimization (`governor.py`, `governance.py`, `orchestrator.py`):** Enforced `<= 400`-token `ACTIVE_CONTEXT.md` cap (`MAX_CONTEXT_CHARS = 1560`), streamlined global `GEMINI.md` with Fast-Path (`<= 15`-line inline) vs. Orchestrated (`update_steps` -> `invoke_subagent` -> `hermes`/`opencode`) routing, and added Windows `AegisBrainDaemonKeepAlive` 5-min Scheduled Task support (`service.py`).
- **Promised CLI & HTTP Routes (`cli.py`, `server.py`):** Added `aegis remember`, `aegis stealth`, `aegis snapshot restore`, `--json`/`--detailed`/`--fix`/`--port`/`--service` flags, working `aegis hook --shell`, and `/status`, `/recall`, `/remember`, `/bootstrap?format=json` endpoints.
