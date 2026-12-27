import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

PACKAGE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = PACKAGE_DIR.parent
if str(PACKAGE_DIR) not in sys.path:
    sys.path.insert(0, str(PACKAGE_DIR))

from aegis.armory import evaluate_skill_security, project_skill, register_skill
from aegis.briefing import OfflineBriefingEngine
from aegis.cli_sync import detect_installed_clis, sync_all_cli_agents, upsert_directive_block
from aegis.code_graph import CodebaseGraph
from aegis.dashboard import render_dashboard_html
from aegis.db import init_db
from aegis.server import create_server
from aegis.skill_sync import check_upstream_skills_updates, format_skill_sync_report, sync_skills_from_github
from aegis.updater import get_whats_new_highlights, is_auto_update_enabled, set_auto_update


class TestSyncAndPromisedFeatures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_tmp = Path(tempfile.mkdtemp(prefix="aegis_feat_test_"))
        cls._orig_env = {k: os.environ.get(k) for k in ("AEGIS_DIR", "AEGIS_ARMORY_DIR", "AEGIS_MODE", "AEGIS_TEST_SANDBOX")}
        os.environ["AEGIS_DIR"] = str(cls.test_tmp / ".aegis-brain")
        os.environ["AEGIS_ARMORY_DIR"] = str(cls.test_tmp / ".aegis-brain" / "armory")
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

    def test_cross_cli_sync_preserves_custom_rules_and_syncs_all_detected(self):
        fake_home = self.test_tmp / "fake_home"
        (fake_home / ".gemini" / "config").mkdir(parents=True, exist_ok=True)
        gemini_cfg = fake_home / ".gemini" / "config" / "GEMINI.md"
        gemini_cfg.write_text(
            "<!-- AEGIS_BRAIN_MINDSET_START -->\nOLD\n<!-- AEGIS_BRAIN_MINDSET_END -->\n\n## Custom Jarvis Rule\nKeep me.",
            encoding="utf-8",
        )
        (fake_home / ".claude").mkdir(parents=True, exist_ok=True)
        (fake_home / ".config" / "opencode").mkdir(parents=True, exist_ok=True)
        (fake_home / "AppData" / "Local" / "hermes" / "skills").mkdir(parents=True, exist_ok=True)
        (fake_home / ".codex").mkdir(parents=True, exist_ok=True)

        with patch("aegis.cli_sync.shutil.which", return_value=None):
            res = sync_all_cli_agents(
                home_dir=fake_home,
                skills_root=REPO_ROOT / "skills",
                configure_directives=True,
                create_missing_configs=False,
            )

        self.assertIn("antigravity", res["detected"])
        self.assertIn("opencode", res["detected"])
        self.assertIn("hermes", res["detected"])
        self.assertIn("claude", res["detected"])
        self.assertIn("codex", res["detected"])

        updated_gem = gemini_cfg.read_text(encoding="utf-8")
        self.assertIn("## Custom Jarvis Rule", updated_gem)
        self.assertIn("Fast-Path", updated_gem)
        self.assertNotIn("\nOLD\n", updated_gem)
        self.assertTrue((fake_home / ".gemini" / "GEMINI.md").exists())
        self.assertTrue((fake_home / ".config" / "opencode" / "skills" / "aegis" / "SKILL.md").exists())
        self.assertTrue((fake_home / "AppData" / "Local" / "hermes" / "skills" / "aegis" / "SKILL.md").exists())
        self.assertFalse((fake_home / ".cursorrules").exists())

    def test_bundled_skills_pass_armory_security_and_sync_cleanly(self):
        for skill_md in (REPO_ROOT / "skills").glob("*/SKILL.md"):
            sec = evaluate_skill_security(skill_md)
            self.assertTrue(sec["passed"], f"Bundled skill failed security gate: {skill_md} -> {sec}")

        fake_home = self.test_tmp / "skill_sync_home"
        (fake_home / ".claude" / "skills").mkdir(parents=True, exist_ok=True)
        (fake_home / ".config" / "opencode" / "skills").mkdir(parents=True, exist_ok=True)

        with patch.dict(os.environ, {"AEGIS_TEST_SANDBOX": "1"}):
            sync_res = sync_skills_from_github(force=True, home_dir=fake_home)
            self.assertIn("aegis", sync_res["synced_skills"])
            self.assertIn("unslop-master", sync_res["synced_skills"])
            self.assertEqual(sync_res["quarantined_skills"], [])
            self.assertTrue((fake_home / ".claude" / "skills" / "aegis" / "SKILL.md").exists())
            self.assertTrue((fake_home / ".config" / "opencode" / "skills" / "unslop-master" / "SKILL.md").exists())

            report = format_skill_sync_report(sync_res)
            self.assertIn("AegisBrain Skill Sync Report", report)
            check_res = check_upstream_skills_updates(home_dir=fake_home)
            self.assertGreaterEqual(len(check_res.get("bundled_skills", [])), 2)

    def test_briefing_shows_whats_new_and_auto_update_setting_persists(self):
        set_auto_update(False)
        self.assertFalse(is_auto_update_enabled())
        set_auto_update(True)
        self.assertTrue(is_auto_update_enabled())

        highlights = get_whats_new_highlights("2.6.0")
        self.assertGreaterEqual(len(highlights), 3)

        briefing = OfflineBriefingEngine.generate_briefing(user_name="Tester")
        self.assertIn("What's New & Updated Features", briefing)
        self.assertIn("Cross-CLI Sync", briefing)
        html_doc = render_dashboard_html()
        self.assertIn("Auto-Updated Skills (GitHub Sync)", html_doc)

    def test_server_wiki_promised_aliases_and_bootstrap_json(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", "/status")
            r1 = conn.getresponse()
            d1 = json.loads(r1.read().decode("utf-8"))
            self.assertEqual(r1.status, 200)
            self.assertEqual(d1["status"], "ok")

            conn.request("POST", "/remember", body=json.dumps({"title": "Wiki Alias", "decision": "Works"}).encode("utf-8"), headers={"Content-Type": "application/json"})
            r2 = conn.getresponse()
            r2.read()
            self.assertEqual(r2.status, 201)

            conn.request("GET", "/recall?q=Wiki")
            r3 = conn.getresponse()
            d3 = json.loads(r3.read().decode("utf-8"))
            self.assertEqual(r3.status, 200)
            self.assertGreaterEqual(d3["count"], 1)

            conn.request("GET", "/bootstrap?format=json")
            r4 = conn.getresponse()
            d4 = json.loads(r4.read().decode("utf-8"))
            self.assertEqual(r4.status, 200)
            self.assertIn("active_context", d4)
            self.assertLessEqual(len(d4["active_context"]), 1600)
        finally:
            conn.close()

    def test_code_graph_ignores_next_build_chunks_and_accepts_str_path(self):
        ws = self.test_tmp / "graph_ws"
        (ws / ".next" / "static" / "chunks").mkdir(parents=True, exist_ok=True)
        (ws / ".next" / "static" / "chunks" / "chunk.js").write_text("function noiseChunk() { return 1; }", encoding="utf-8")
        (ws / "app.py").write_text("def clean_fn():\n    return 42\n", encoding="utf-8")

        g = CodebaseGraph(str(ws))
        res = g.index_workspace()
        self.assertEqual(res["files_indexed"], 1)
        self.assertTrue(any(n["name"] == "clean_fn" for n in g.nodes.values()))
        self.assertFalse(any(n["name"] == "noiseChunk" for n in g.nodes.values()))

    def test_armory_projects_to_codex_cursor_windsurf_aider(self):
        skill_text = (REPO_ROOT / "skills" / "aegis" / "SKILL.md").read_text(encoding="utf-8")
        register_skill(name="aegis", description="Aegis controller", category="memory", content=skill_text)
        for target in ("codex", "cursor", "windsurf", "aider"):
            tdir = self.test_tmp / f"proj_{target}"
            res = project_skill("aegis", target_agent=target, target_dir=tdir)
            self.assertEqual(res["mode"], "copy")
            self.assertTrue((tdir / "aegis" / "SKILL.md").exists())

    def test_cli_hook_bootstrap_json_stealth_and_remember(self):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(PACKAGE_DIR)
        r_hook = subprocess.run([sys.executable, "-m", "aegis.cli", "hook", "--shell", "bash"], capture_output=True, text=True, env=env)
        self.assertEqual(r_hook.returncode, 0)
        self.assertIn("aegis bootstrap", r_hook.stdout)

        r_boot = subprocess.run([sys.executable, "-m", "aegis.cli", "bootstrap", "--json"], capture_output=True, text=True, env=env)
        self.assertEqual(r_boot.returncode, 0)
        self.assertIn("estimated_tokens", r_boot.stdout)


if __name__ == "__main__":
    unittest.main()
