import http.client
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

import sys
PACKAGE_DIR = Path(__file__).resolve().parent.parent
if str(PACKAGE_DIR) not in sys.path:
    sys.path.insert(0, str(PACKAGE_DIR))

from aegis.code_graph import init_graph_db
from aegis.config import get_aegis_dir, get_db_path
from aegis.db import get_recent_decisions, init_db, record_decision, track_pr
from aegis.hygiene import format_refresh_report, get_hygiene_state, is_refresh_due, refresh_and_prune_brain
from aegis.server import create_server
from aegis.snapshot import create_snapshot, list_snapshots


class TestHygieneAndRefresh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_tmp = Path(tempfile.mkdtemp(prefix="aegis_hyg_test_"))
        cls._orig_env = {k: os.environ.get(k) for k in ("AEGIS_DIR", "AEGIS_MODE")}
        os.environ["AEGIS_DIR"] = str(cls.test_tmp)
        os.environ["AEGIS_MODE"] = "public"
        init_db()
        init_graph_db()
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

    def test_refresh_prunes_polluted_graph_snaps_orphans_and_preserves_essential_data(self):
        # 1. Seed essential data (must survive refresh)
        record_decision("ARCH", "Keep Important", "Preserve SQLite WAL", "Core architectural invariant")
        record_decision("ARCH", "Duplicate Rule", "Exact duplicate text")
        record_decision("ARCH", "Duplicate Rule", "Exact duplicate text")
        track_pr("org/app", 42, "Important open PR", "open")

        # 2. Seed polluted AST graph nodes (.next, node_modules, clean file)
        with sqlite3.connect(get_db_path()) as conn:
            conn.execute("INSERT OR REPLACE INTO graph_nodes (id, name, kind, file_path) VALUES ('file:web/.next/chunk.js', 'chunk', 'file', 'web/.next/chunk.js')")
            conn.execute("INSERT OR REPLACE INTO graph_nodes (id, name, kind, file_path) VALUES ('file:node_modules/pkg/a.js', 'a', 'file', 'node_modules/pkg/a.js')")
            conn.execute("INSERT OR REPLACE INTO graph_nodes (id, name, kind, file_path) VALUES ('file:src/app.py', 'app', 'file', 'src/app.py')")
            conn.execute("INSERT OR REPLACE INTO graph_edges (source, target, relation) VALUES ('file:web/.next/chunk.js', 'mod:react', 'imports')")
            conn.execute("INSERT OR REPLACE INTO graph_edges (source, target, relation) VALUES ('file:src/app.py', 'mod:json', 'imports')")
            conn.commit()

        # 3. Seed old snapshots & orphan zero-byte / temp files
        snap_root = get_aegis_dir() / "snapshots"
        for idx in range(7):
            sdir = snap_root / f"{1700000000 + idx}_old"
            sdir.mkdir(parents=True, exist_ok=True)
            (sdir / "manifest.json").write_text(json.dumps({"snapshot_id": sdir.name, "timestamp": 1700000000 + idx, "files": []}), encoding="utf-8")

        (get_aegis_dir() / "test.txt").write_text("", encoding="utf-8")
        (get_aegis_dir() / "stale.tmp").write_text("junk", encoding="utf-8")
        (get_aegis_dir() / "config.json").write_text('{"auto_update": true}', encoding="utf-8")

        # Dry-run must not mutate
        dry = refresh_and_prune_brain(keep_snapshots=4, dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertGreaterEqual(dry["graph_nodes_removed"], 2)
        self.assertGreaterEqual(dry["snapshots_removed"], 3)
        self.assertTrue((get_aegis_dir() / "test.txt").exists())

        # Real run cleans junk while keeping essential data
        rep = refresh_and_prune_brain(keep_snapshots=4, dry_run=False)
        self.assertFalse(rep["dry_run"])
        self.assertGreaterEqual(rep["graph_nodes_removed"], 2)
        self.assertEqual(rep["db_rows_pruned"]["duplicate_decisions"], 1)
        self.assertFalse((get_aegis_dir() / "test.txt").exists())
        self.assertFalse((get_aegis_dir() / "stale.tmp").exists())
        self.assertTrue((get_aegis_dir() / "config.json").exists())
        self.assertLessEqual(len(list_snapshots()), 4)

        decisions = get_recent_decisions(limit=20)
        titles = [d["title"] for d in decisions]
        self.assertIn("Keep Important", titles)
        self.assertEqual(titles.count("Duplicate Rule"), 1)

        with sqlite3.connect(get_db_path()) as conn:
            remaining = [r[0] for r in conn.execute("SELECT id FROM graph_nodes").fetchall()]
            self.assertIn("file:src/app.py", remaining)
            self.assertNotIn("file:web/.next/chunk.js", remaining)

        self.assertFalse(is_refresh_due())
        self.assertIn("AegisBrain Refresh & Hygiene Report", format_refresh_report(rep))
        self.assertTrue(get_hygiene_state().get("last_refresh_at"))

    def test_http_api_refresh_endpoint(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("POST", "/api/refresh", body=json.dumps({"dry_run": True}).encode("utf-8"), headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(resp.status, 200)
            self.assertTrue(data["dry_run"])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
