import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PACKAGE_DIR = Path(__file__).resolve().parent.parent
if str(PACKAGE_DIR) not in sys.path:
    sys.path.insert(0, str(PACKAGE_DIR))

from aegis import config, diagnostics, hooks, orchestrator, taste, updater
from aegis.db import get_active_alerts, get_recent_decisions, get_tracked_prs, init_db, record_decision, track_pr
from aegis.governance import DEFAULT_GOVERNANCE, SUPPORTED_FRONTIER_MODELS


class TestPrivacyUpdaterAndWorkers(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="aegis_priv_test_"))
        self.prev_dir = os.environ.get("AEGIS_DIR")
        self.prev_mode = os.environ.get("AEGIS_MODE")
        os.environ["AEGIS_DIR"] = str(self.tmp)
        os.environ["AEGIS_MODE"] = "public"
        init_db()

    def tearDown(self):
        if self.prev_dir is None:
            os.environ.pop("AEGIS_DIR", None)
        else:
            os.environ["AEGIS_DIR"] = self.prev_dir
        if self.prev_mode is None:
            os.environ.pop("AEGIS_MODE", None)
        else:
            os.environ["AEGIS_MODE"] = self.prev_mode
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_seed_initial_knowledge_has_no_personal_pr_or_author_leaks(self):
        hooks.seed_initial_knowledge()
        prs = get_tracked_prs()
        self.assertEqual(prs, [], "Fresh seed must never inject personal tracked PRs")

        decs = get_recent_decisions(limit=20)
        self.assertGreaterEqual(len(decs), 1)
        joined = " ".join(
            f"{d.get('title', '')} {d.get('decision', '')} {d.get('rationale', '')}"
            for d in decs
        ).lower()
        self.assertNotIn("spring-ai", joined)
        self.assertNotIn("p:\\open-source", joined)
        self.assertNotIn("priyanshu", joined)

    def test_purge_author_seed_data_preserves_user_prs(self):
        track_pr("spring-projects/spring-ai", 7308, "Old seed PR", "open")
        track_pr("acme/user-project", 42, "User's own PR", "open")
        record_decision("ARCHITECTURE", "OTel GenAI Request Attributes & Low Cardinality", "Legacy seed")
        record_decision("GENERAL", "User Decision", "Keep this user decision")

        res = hooks.purge_author_seed_data()
        self.assertEqual(res["removed_prs"], 1)
        self.assertEqual(res["removed_decisions"], 1)

        remaining_prs = get_tracked_prs()
        self.assertEqual(len(remaining_prs), 1)
        self.assertEqual(remaining_prs[0]["repo"], "acme/user-project")

        remaining_decs = get_recent_decisions(limit=10)
        self.assertEqual(len(remaining_decs), 1)
        self.assertEqual(remaining_decs[0]["title"], "User Decision")

    def test_taste_and_diagnostics_are_generic_and_valid(self):
        with patch.dict(os.environ, {"AEGIS_USER_NAME": "BrotherUser"}):
            prof = taste.load_taste_profile()
            self.assertEqual(prof["user_name"], "BrotherUser")
        self.assertNotIn("Intel i5-12500H", str(taste.DEFAULT_TASTE_PROFILE))

        issue_url = diagnostics.get_github_issue_url("Bug", "Details")
        self.assertIn("https://github.com/PG300604/aegis-brain/issues/new", issue_url)
        self.assertNotIn("PriyanshuLathi", issue_url)

    def test_gemini_hydrogen_and_helium_governance_support(self):
        self.assertIn("gemini-hydrogen-high", SUPPORTED_FRONTIER_MODELS)
        self.assertIn("gemini-helium-high", SUPPORTED_FRONTIER_MODELS)
        self.assertTrue(
            "hydrogen" in DEFAULT_GOVERNANCE["manager_model"]
            or "helium" in DEFAULT_GOVERNANCE["manager_model"]
        )

    def test_updater_semver_and_notice(self):
        self.assertTrue(updater.is_newer_version("2.7.0", "2.6.0"))
        self.assertTrue(updater.is_newer_version("2.6.1", "2.6.0"))
        self.assertFalse(updater.is_newer_version("2.6.0", "2.6.0"))
        self.assertFalse(updater.is_newer_version("2.5.9", "2.6.0"))

        notice = updater.format_update_notice(
            {"update_available": True, "latest_version": "2.7.0", "current_version": "2.6.0"}
        )
        self.assertIn("UPDATE AVAILABLE", notice)
        self.assertIn("aegis update", notice)
        self.assertEqual(updater.format_update_notice({"update_available": False}), "")

    def test_hermes_and_opencode_cli_invocation(self):
        with patch("aegis.orchestrator.subprocess.run") as mock_run:
            mock_run.return_value.returncode = 0
            mock_run.return_value.stdout = "def add(a, b):\n    return a + b"
            out_h = orchestrator._run_hermes_cli("hermes.exe", "write add")
            self.assertEqual(out_h, "def add(a, b):\n    return a + b")
            called_cmd = mock_run.call_args[0][0]
            self.assertIn("chat", called_cmd)
            self.assertIn("-Q", called_cmd)

            out_o = orchestrator._run_opencode_cli(r"C:\npm\opencode.CMD", "write add")
            self.assertEqual(out_o, "def add(a, b):\n    return a + b")
            called_oc = mock_run.call_args[0][0]
            if os.name == "nt":
                self.assertEqual(called_oc[:2], ["cmd", "/c"])
            self.assertIn("run", called_oc)


if __name__ == "__main__":
    unittest.main()
