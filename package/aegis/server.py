import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn
from typing import Any, Dict
from .config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    get_aegis_dir,
    get_current_mode,
    set_current_mode,
)

# Under pythonw.exe, stdout/stderr are None. Redirect to daemon.log (line-buffered)
if sys.stdout is None or sys.stderr is None:
    try:
        log_f = open(get_aegis_dir() / "daemon.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_f
        if sys.stderr is None:
            sys.stderr = log_f
    except Exception:
        pass
from .db import (
    get_active_alerts,
    get_recent_decisions,
    get_tracked_prs,
    get_tracked_repos,
    init_db,
    record_decision,
    record_session,
    search_memories,
    track_pr,
    unwatch_repo,
    watch_repo,
)
from .governor import generate_active_context
from .proxy import forward_chat_completion
from .watchdog import WatchdogRunner, sweep_tracked_prs, sweep_tracked_repos
from .caffeinate import (
    enable_caffeinate,
    disable_caffeinate,
    get_caffeinate_status,
    remote_suspend_pc,
    remote_shutdown_pc,
)
from .remote import handle_twilio_webhook
from .dashboard import render_dashboard_html, get_dashboard_summary, record_feedback
from .snapshot import restore_snapshot, list_snapshots


class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64


class AegisRequestHandler(BaseHTTPRequestHandler):
    """Zero-dependency HTTP API for Aegis Brain."""

    MAX_BODY_BYTES = 10 * 1024 * 1024

    @staticmethod
    def _is_local_origin(origin: str, allow_path: bool = False) -> bool:
        if not origin:
            return False
        parsed = urllib.parse.urlparse(origin.strip())
        if "@" in parsed.netloc or (not allow_path and (parsed.path not in ("", "/") or parsed.query or parsed.fragment)):
            return False
        try:
            _ = parsed.port
        except ValueError:
            return False
        return parsed.scheme.lower() in ("http", "https") and (parsed.hostname or "").lower() in ("localhost", "127.0.0.1", "::1")

    def _is_trusted_post_origin(self) -> bool:
        origin = self.headers.get("Origin", "").strip()
        if origin:
            return self._is_local_origin(origin)
        referer = self.headers.get("Referer", "").strip()
        if referer:
            return self._is_local_origin(referer, allow_path=True)
        return True

    def _send_json(self, status_code: int, data: Any) -> None:
        payload = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        origin = self.headers.get("Origin", "")
        if self._is_local_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
        self.end_headers()
        self.wfile.write(payload)

    def _send_text(self, status_code: int, text: str) -> None:
        payload = text.encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "text/markdown; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        origin = self.headers.get("Origin", "")
        if self._is_local_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
        self.end_headers()
        self.wfile.write(payload)

    def _send_xml(self, status_code: int, xml_text: str) -> None:
        payload = xml_text.encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/xml; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        origin = self.headers.get("Origin", "")
        if self._is_local_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
        self.end_headers()
        self.wfile.write(payload)

    def _send_html(self, status_code: int, html_str: str) -> None:
        payload = html_str.encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        origin = self.headers.get("Origin", "")
        if self._is_local_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
        self.end_headers()
        self.wfile.write(payload)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        origin = self.headers.get("Origin", "")
        if self._is_local_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        params = urllib.parse.parse_qs(parsed.query)

        if path in ("", "/health", "/status"):
            self._send_json(200, {
                "status": "ok",
                "service": "aegis-brain",
                "mode": get_current_mode(),
                "version": "2.6.0",
            })
        elif path == "/bootstrap":
            workspace_param = params.get("workspace", [None])[0]
            ws_path = Path(workspace_param) if workspace_param else None
            context_md = generate_active_context(ws_path)
            if params.get("format", [""])[0].lower() == "json":
                self._send_json(200, {
                    "active_context": context_md,
                    "estimated_tokens": max(1, len(context_md) // 4),
                    "version": "2.6.0",
                })
            else:
                self._send_text(200, context_md)
        elif path in ("/search", "/recall"):
            query = params.get("q", [""])[0]
            try:
                limit = max(1, min(100, int(params.get("limit", [10])[0])))
            except (TypeError, ValueError):
                limit = 10
            results = search_memories(query, limit=limit) if query else get_recent_decisions(limit=limit)
            self._send_json(200, {"query": query, "count": len(results), "results": results})
        elif path == "/decisions":
            limit = int(params.get("limit", [10])[0])
            category = params.get("category", [None])[0]
            decisions = get_recent_decisions(limit=limit, category=category)
            self._send_json(200, decisions)
        elif path == "/tracked_prs":
            prs = get_tracked_prs()
            self._send_json(200, prs)
        elif path == "/tracked_repos":
            repos = get_tracked_repos()
            self._send_json(200, repos)
        elif path == "/alerts":
            alerts = get_active_alerts()
            self._send_json(200, alerts)
        elif path == "/caffeinate":
            self._send_json(200, get_caffeinate_status())
        elif path == "/dashboard":
            self._send_html(200, render_dashboard_html())
        elif path == "/api/dashboard":
            self._send_json(200, get_dashboard_summary())
        elif path == "/api/skills":
            from .skill_scout import get_installed_skills_inventory, get_discovered_skills
            installed = sorted(list(get_installed_skills_inventory()))
            discovered = get_discovered_skills()
            self._send_json(200, {"installed_count": len(installed), "installed_skills": installed, "discovered": discovered})
        else:
            self._send_json(404, {"error": "Not Found", "path": self.path})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        content_type = self.headers.get("Content-Type", "")

        if path not in ("/webhook/twilio", "/webhook/whatsapp") and not self._is_trusted_post_origin():
            self.close_connection = True
            self._send_json(403, {"error": "Forbidden: untrusted cross-site POST origin"})
            return

        body: Dict[str, Any] = {}
        form_params: Dict[str, Any] = {}

        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length header"})
            return
        if length < 0 or length > self.MAX_BODY_BYTES:
            self.close_connection = True
            self._send_json(413 if length > self.MAX_BODY_BYTES else 400, {"error": "Invalid payload size"})
            return
        raw_bytes = self.rfile.read(length) if length > 0 else b""

        if "application/x-www-form-urlencoded" in content_type:
            raw_text = raw_bytes.decode("utf-8", errors="ignore")
            form_params = urllib.parse.parse_qs(raw_text)
        elif raw_bytes:
            try:
                body = json.loads(raw_bytes.decode("utf-8", errors="ignore"))
            except Exception as e:
                self._send_json(400, {"error": f"Invalid JSON payload: {str(e)}"})
                return

        if path in ("/webhook/twilio", "/webhook/whatsapp"):
            post_data = form_params if form_params else body
            from .remote import load_remote_config
            cfg = load_remote_config()
            twilio_auth_token = str(cfg.get("auth_token") or "").strip()
            twilio_sig = self.headers.get("X-Twilio-Signature", "").strip()
            if twilio_auth_token and form_params:
                if not twilio_sig:
                    self._send_json(403, {"error": "Missing X-Twilio-Signature header"})
                    return
                import base64
                import hashlib
                import hmac
                host_hdr = self.headers.get("Host", f"{DEFAULT_HOST}:{DEFAULT_PORT}")
                scheme = self.headers.get("X-Forwarded-Proto", "http")
                full_url = f"{scheme}://{host_hdr}{self.path}"
                flat_params = {k: (v[0] if isinstance(v, list) else str(v)) for k, v in form_params.items()}
                signed_data = full_url + "".join(f"{k}{flat_params[k]}" for k in sorted(flat_params))
                expected_sig = base64.b64encode(
                    hmac.new(twilio_auth_token.encode("utf-8"), signed_data.encode("utf-8"), hashlib.sha1).digest()
                ).decode("utf-8")
                if not hmac.compare_digest(twilio_sig, expected_sig):
                    self._send_json(403, {"error": "Invalid X-Twilio-Signature"})
                    return
            twiml = handle_twilio_webhook(post_data)
            self._send_xml(200, twiml)
            return
        elif path == "/caffeinate":
            action = body.get("action", "status")
            if action in ("on", "enable"):
                ok, msg = enable_caffeinate(keep_display=body.get("keep_display", False))
                self._send_json(200, {"active": True, "message": msg})
            elif action in ("off", "disable"):
                ok, msg = disable_caffeinate()
                self._send_json(200, {"active": False, "message": msg})
            else:
                self._send_json(200, get_caffeinate_status())
            return
        elif path == "/power/sleep":
            ok, msg = remote_suspend_pc()
            self._send_json(200, {"status": "sleep_initiated" if ok else "error", "message": msg})
            return
        elif path == "/power/shutdown":
            try:
                delay = max(1, min(3600, int(body.get("delay", 15))))
            except (TypeError, ValueError):
                self._send_json(400, {"error": "Invalid 'delay' integer"})
                return
            ok, msg = remote_shutdown_pc(delay_seconds=delay)
            self._send_json(200, {"status": "shutdown_scheduled" if ok else "error", "message": msg})
            return
        elif path == "/api/feedback":
            data = form_params if form_params else body
            cat = data.get("category", ["general"])[0] if isinstance(data.get("category"), list) else data.get("category", "general")
            rating_val = data.get("rating", [5])[0] if isinstance(data.get("rating"), list) else data.get("rating", 5)
            comment_val = data.get("comment", [""])[0] if isinstance(data.get("comment"), list) else data.get("comment", "")
            task_ref = data.get("task_ref", [""])[0] if isinstance(data.get("task_ref"), list) else data.get("task_ref", "")
            try:
                rating_int = max(1, min(5, int(rating_val)))
            except (TypeError, ValueError):
                self._send_json(400, {"error": "Invalid 'rating' integer"})
                return
            fb_id = record_feedback(category=str(cat), rating=rating_int, comment=str(comment_val), task_ref=str(task_ref))
            if "application/x-www-form-urlencoded" in content_type:
                self.send_response(303)
                self.send_header("Location", "/dashboard")
                self.end_headers()
            else:
                self._send_json(201, {"status": "recorded", "id": fb_id})
            return
        elif path == "/api/restore":
            qs = urllib.parse.parse_qs(parsed.query)
            snap_id = qs.get("id", [""])[0] or str(body.get("id", ""))
            snap_id = snap_id.strip()
            ok, msg = restore_snapshot(snap_id)
            self._send_json(200 if ok else 400, {"success": ok, "message": msg})
            return
        elif path == "/api/refresh":
            from .hygiene import refresh_and_prune_brain
            try:
                keep_snaps = max(3, int(body.get("keep_snapshots", 15)))
            except (TypeError, ValueError):
                self._send_json(400, {"error": "Invalid 'keep_snapshots' integer"})
                return
            ws_val = Path(body["workspace"]) if body.get("workspace") else None
            rep = refresh_and_prune_brain(
                workspace_path=ws_val,
                keep_snapshots=keep_snaps,
                reindex_workspace=bool(body.get("reindex", False)),
                dry_run=bool(body.get("dry_run", False)),
            )
            self._send_json(200, rep)
            return
        elif path == "/api/skills/recommend":
            query = body.get("query") or body.get("task") or body.get("prompt") or ""
            from .arsenal_optimizer import ArsenalOptimizer
            from .jev import JevDecisionEngine
            plan = ArsenalOptimizer.analyze_and_optimize(query)
            jev = JevDecisionEngine()
            decision = jev.decide(query)
            self._send_json(200, {
                "query": query,
                "detected_niches": plan.detected_niches,
                "activated_skills": plan.activated_skills,
                "model_tier": decision.model_tier.value if hasattr(decision.model_tier, "value") else str(decision.model_tier),
                "risk_level": decision.risk_level.value if hasattr(decision.risk_level, "value") else str(decision.risk_level),
                "recommended_worker": decision.recommended_worker,
                "rationale": decision.rationale,
            })
            return

        if path in ("/decision", "/remember"):
            row_id = record_decision(
                category=body.get("category", "GENERAL"),
                title=body.get("title", "Untitled Decision"),
                decision=body.get("decision", ""),
                rationale=body.get("rationale", ""),
                tags=body.get("tags"),
                session_id=body.get("session_id"),
            )
            self._send_json(201, {"status": "recorded", "id": row_id})
        elif path == "/session":
            success = record_session(
                session_id=body.get("id", "default"),
                agent_name=body.get("agent_name", "unknown"),
                workspace_path=body.get("workspace_path", str(Path.cwd())),
                summary=body.get("summary", ""),
            )
            self._send_json(200, {"status": "recorded" if success else "bypassed_private_mode"})
        elif path == "/mode":
            new_mode = body.get("mode")
            if not new_mode:
                self._send_json(400, {"error": "Missing 'mode' field"})
                return
            try:
                active_mode = set_current_mode(new_mode)
                self._send_json(200, {"status": "ok", "mode": active_mode})
            except ValueError as ve:
                self._send_json(400, {"error": str(ve)})
        elif path == "/tracked_prs":
            repo_val = str(body.get("repo", "")).strip()
            title_val = str(body.get("title", "")).strip()
            if not repo_val or "pr_number" not in body or not title_val:
                self._send_json(400, {"error": "Missing required fields: 'repo', 'pr_number', 'title'"})
                return
            try:
                pr_num = int(body["pr_number"])
            except (TypeError, ValueError):
                self._send_json(400, {"error": "Invalid 'pr_number' integer"})
                return
            track_pr(
                repo=repo_val,
                pr_number=pr_num,
                title=title_val,
                status=body.get("status", "open"),
                labels=body.get("labels"),
                ci_status=body.get("ci_status", "pending"),
            )
            self._send_json(200, {"status": "tracked"})
        elif path == "/tracked_repos":
            repo_name = str(body.get("repo", "")).strip()
            if not repo_name:
                self._send_json(400, {"error": "Missing 'repo' field"})
                return
            if body.get("action") == "unwatch":
                removed = unwatch_repo(repo_name)
                self._send_json(200, {"status": "unwatched" if removed else "not_found", "repo": repo_name})
            else:
                watch_repo(
                    repo=repo_name,
                    last_seen_pr=body.get("last_seen_pr"),
                    auto_track_prs=bool(body.get("auto_track_prs", True)),
                )
                self._send_json(200, {"status": "watching", "repo": repo_name})
        elif path == "/watchdog/poll":
            repo_alerts = sweep_tracked_repos()
            pr_alerts = sweep_tracked_prs()
            self._send_json(200, {"status": "polled", "new_alerts": repo_alerts + pr_alerts})
        elif path == "/v1/chat/completions":
            status_code, resp_payload = forward_chat_completion(body)
            self._send_json(status_code, resp_payload)
        elif path == "/shutdown":
            self._send_json(200, {"status": "shutting_down", "service": "aegis-brain"})
            import time
            def _kill():
                time.sleep(0.2)
                self.server.shutdown()
            import threading
            threading.Thread(target=_kill, daemon=True).start()
        else:
            self._send_json(404, {"error": "Not Found", "path": self.path})

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress noisy standard HTTP access logs
        return


def create_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    init_db()
    ThreadingHTTPServer.allow_reuse_address = True
    server = ThreadingHTTPServer((host, port), AegisRequestHandler)
    return server


def run_daemon(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, watchdog_interval: int = 300, respect_bye_pause: bool = False) -> None:
    from .service import is_daemon_paused_by_bye, is_daemon_running, set_daemon_paused_by_bye
    if respect_bye_pause and is_daemon_paused_by_bye():
        return
    set_daemon_paused_by_bye(False)
    if is_daemon_running():
        # Daemon already running on target port, exit cleanly
        return

    init_db()
    watchdog = WatchdogRunner(interval_seconds=watchdog_interval)
    watchdog.start()

    # Auto-spawn Telegram long-polling thread if configured
    try:
        from .remote import load_remote_config, poll_telegram_updates
        import threading
        cfg = load_remote_config()
        if cfg.get("provider", "telegram").lower() == "telegram" and cfg.get("telegram_token"):
            telegram_thread = threading.Thread(target=poll_telegram_updates, daemon=True, name="AegisTelegramPoller")
            telegram_thread.start()
    except Exception:
        pass

    server = create_server(host, port)
    print(f"[AegisBrain] Neural memory daemon running on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        watchdog.stop()
        server.server_close()
        print("[AegisBrain] Daemon shut down cleanly.")


if __name__ == "__main__":
    keepalive_mode = "--keepalive" in sys.argv
    run_daemon(respect_bye_pause=keepalive_mode)
