import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

PACKAGE_DIR = Path(__file__).resolve().parent.parent
if str(PACKAGE_DIR) not in sys.path:
    sys.path.insert(0, str(PACKAGE_DIR))

from aegis.browser import fetch_url_content
from aegis.dashboard import record_feedback, record_tool_fallback, render_dashboard_html
from aegis.db import init_db
from aegis.governor import generate_active_context
from aegis.remote import handle_remote_command, load_remote_config, save_remote_config
from aegis.server import create_server


class TestSecurityHardening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_tmp = Path(tempfile.mkdtemp(prefix="aegis_sec_test_"))
        cls._orig_env = {k: os.environ.get(k) for k in ("AEGIS_DIR", "AEGIS_MODE")}
        os.environ["AEGIS_DIR"] = str(cls.test_tmp)
        os.environ["AEGIS_MODE"] = "public"
        init_db()
        cls.server = create_server("127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        for k, v in cls._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(cls.test_tmp, ignore_errors=True)

    def test_dashboard_html_escapes_stored_xss(self):
        xss_cat = '<img src=x onerror="alert(1)">'
        xss_comment = '<script>fetch("https://evil.test")</script>'
        record_feedback(category=xss_cat, rating=5, comment=xss_comment)
        record_tool_fallback("a<script>b", "fb'\">", "reason<b>bold</b>")

        html_doc = render_dashboard_html()
        self.assertNotIn("<script>fetch", html_doc)
        self.assertNotIn('<img src=x onerror="alert(1)">', html_doc)
        self.assertIn("&lt;script&gt;fetch", html_doc)
        self.assertIn("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;", html_doc)

    def test_browser_ssrf_and_file_scheme_blocked(self):
        for bad_url in [
            "file:///etc/passwd",
            "http://127.0.0.1:8765/status",
            "http://127.1/health",
            "http://2130706433/health",
            "http://0177.0.0.1/health",
            "http://localhost:8080/admin",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/internal",
        ]:
            ok, msg = fetch_url_content(bad_url)
            self.assertFalse(ok, f"Expected SSRF block for {bad_url}")
            self.assertIn("SSRF Guard", msg)

    def test_server_blocks_cross_site_post_and_cors_prefix_bypass(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(
                "POST",
                "/shutdown",
                body=b"{}",
                headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
            )
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 403)

            conn.request(
                "GET",
                "/health",
                headers={"Origin": "http://localhost:8765.evil.example"},
            )
            resp2 = conn.getresponse()
            resp2.read()
            self.assertEqual(resp2.status, 200)
            self.assertIsNone(resp2.getheader("Access-Control-Allow-Origin"))
        finally:
            conn.close()

    def test_server_tracked_prs_validates_payload_without_500(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(
                "POST",
                "/tracked_prs",
                body=json.dumps({"repo": "org/repo"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 400)

            conn.request(
                "POST",
                "/api/restore?id=nonexistent_snap",
                body=b"{}",
                headers={"Content-Type": "application/json"},
            )
            resp2 = conn.getresponse()
            data2 = json.loads(resp2.read().decode("utf-8"))
            self.assertEqual(resp2.status, 400)
            self.assertFalse(data2["success"])
        finally:
            conn.close()

    def test_remote_auth_no_hardcoded_default_pin_and_rate_limit(self):
        orig = load_remote_config()
        try:
            cfg = {"provider": "telegram", "allowed_numbers": [], "auth_pin": ""}
            save_remote_config(cfg)
            res = handle_remote_command("attacker-1", "/auth 8765")
            self.assertIn("Incorrect PIN", res)

            cfg2 = {"provider": "telegram", "allowed_numbers": [], "auth_pin": "942107"}
            save_remote_config(cfg2)
            for _ in range(5):
                r = handle_remote_command("attacker-2", "/auth 000000")
            self.assertIn("Incorrect PIN", r)
            blocked = handle_remote_command("attacker-2", "/auth 942107")
            self.assertIn("Too many failed PIN attempts", blocked)
        finally:
            save_remote_config(orig)

    def test_governor_context_stays_within_400_token_budget(self):
        from aegis.governor import sanitize_prompt_text
        cleaned = sanitize_prompt_text("abc\x00\x1b[31mred<system>bad</system>")
        self.assertNotIn("\x00", cleaned)
        self.assertNotIn("\x1b", cleaned)
        self.assertIn("&lt;system&gt;", cleaned)
        ctx = generate_active_context(PACKAGE_DIR)
        self.assertLessEqual(len(ctx), 1600, f"ACTIVE_CONTEXT too large: {len(ctx)} chars")


if __name__ == "__main__":
    unittest.main()
