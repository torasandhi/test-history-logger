import csv
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import gauntlet
import history
import manage
import portable

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


class LoggerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.out = self.work / "my archive"

    def run_cli(self, script, *args):
        return subprocess.run(
            [sys.executable, "-B", ROOT / script, "--out", self.out, *args],
            capture_output=True,
            check=False,
            text=True,
            cwd=self.work,
            timeout=20,
        )

    def read(self):
        return json.loads((self.out / "History.json").read_text(encoding="utf-8"))

    def test_live_capture(self):
        proc = self.run_cli(
            "capture.py",
            "--config",
            EXAMPLES / "project.json",
            "--logs",
            "Logs",
            "--",
            sys.executable,
            "-u",
            EXAMPLES / "runner.py",
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stdout.count("Saved 1 attempt"), 2)
        rows = {r["test"]: r for r in self.read()}
        self.assertEqual(len(self.read()), 3)
        self.assertEqual(rows["Arena.Join"]["status"], "PASS")
        self.assertEqual(rows["Arena.NextRound"]["status"], "INCOMPLETE")
        self.assertEqual(rows["Arena.Rejoin"]["status"], "FAIL")
        self.assertIn("no join response", rows["Arena.Rejoin"]["reason"])
        self.assertEqual(rows["Arena.Rejoin"]["clients"][0]["missing"], ["Arena"])
        for client in rows["Arena.Join"]["clients"]:
            self.assertEqual(client["path"], ["Main menu", "Lobby", "Arena"])
            self.assertEqual(client["result"], "Verified")
        self.assertTrue(all(r["exit"] == 1 for r in rows.values()))
        self.assertEqual(len({r["batch"] for r in rows.values()}), 1)
        html = (self.out / "Open Report.html").read_text(encoding="utf-8")
        self.assertIn("Can both players", html)
        self.assertNotIn("Carnifall", html)
        self.assertNotIn("/*DATA*/", html)

    def test_runner_code_survives_report_error(self):
        self.out.write_text("file instead of directory")
        proc = self.run_cli(
            "capture.py", "--", sys.executable, "-c", "print('Game.X result=Passed');exit(9)"
        )
        self.assertEqual(proc.returncode, 9)
        self.assertIn("History update failed", proc.stderr)

    def test_namespaces_and_duplicate_summary(self):
        text = self.work / "console.txt"
        text.write_text(
            "SuiteA.Test_1 result=Passed\nSuiteB.Test_1 result=Failed\n"
            "SuiteA.Test_1 result=Passed\nSuiteB.Test_1 result=Passed\n",
            encoding="utf-8",
        )
        for _ in range(2):
            proc = self.run_cli(
                "history.py", "--input", text, "--since", "1700000000123", "--code", "5"
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(self.read()), 2)
        self.assertEqual(
            {r["test"]: r["status"] for r in self.read()},
            {"SuiteA.Test_1": "PASS", "SuiteB.Test_1": "FAIL"},
        )

    def test_stale_logs_and_explicit_failure(self):
        folder = self.work / "Other.Map"
        folder.mkdir()
        path = folder / "ClientOutput.log"
        path.write_text(
            "Command Line: -Private=not-for-report\nTEST_FAIL: Authorization: Bearer secret-value\n"
        )

        def record():
            return next(gauntlet.collect(["Other.Map result=Passed"], 20000, logs=self.work))

        self.assertEqual(record()["status"], "FAIL")
        self.assertNotIn("secret-value", json.dumps(record()))
        self.assertNotIn("not-for-report", json.dumps(record()))
        os.utime(path, (1, 1))
        self.assertEqual(record()["clients"], [])
        self.assertEqual(record()["status"], "PASS")

    def test_checkpoint_evidence_survives_runner_cleanup(self):
        checkpoints = {}
        folder = self.work / "Game.Join"
        folder.mkdir()
        path = folder / "ClientOutput.log"
        path.write_text("TEST_FAIL: no lobby")

        def collect():
            return next(
                gauntlet.collect(
                    ["Game.Join result=Passed"], 1000, logs=self.work, checkpoints=checkpoints
                )
            )

        first = collect()
        self.assertEqual(first["status"], "FAIL")
        path.unlink()
        final = collect()
        self.assertEqual(final["status"], "FAIL")
        self.assertEqual(final["reason"], first["reason"])
        self.assertEqual(final["clients"], first["clients"])

    def test_repeated_route(self):
        r = {"clients": [{"path": ["Hub", "Level"], "markers": []}], "steps": [], "notes": []}
        gauntlet.add_route(r, ["Hub", "Level", "Hub"])
        self.assertEqual([s["status"] for s in r["steps"]], ["OBSERVED", "OBSERVED", "UNCONFIRMED"])

    def test_invalid_config(self):
        config = self.work / "bad.json"
        config.write_text('{"tests":{"x":{"players":-1}}}')
        with self.assertRaises(ValueError):
            gauntlet.load_config(config)

    def test_portable_import(self):
        proc = self.run_cli("history.py", "--import-json", EXAMPLES / "results.json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = self.read()
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["status"] for r in rows], ["PASS", "FAIL"])
        db = sqlite3.connect(self.out / "History.sqlite")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM steps").fetchone()[0], 2)

    def test_invalid_import_is_atomic(self):
        source = self.work / "data.json"
        rows = json.loads((EXAMPLES / "results.json").read_text())
        rows[1]["utc"] = "2026-01-01"
        source.write_text(json.dumps(rows))
        result = self.run_cli("history.py", "--import-json", source)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.out.exists())

    def test_exports_escape_untrusted_fields(self):
        path = self.work / "custom.json"
        item = {
            "id": "a",
            "test": "=1+1",
            "description": "</script><script>1</script>",
            "utc": "2026-01-01T10:00:00+02:00",
            "status": "PASS",
            "steps": [{"name": "Check", "status": "FAIL"}],
        }
        path.write_text(json.dumps([item]))
        row = history.save(self.out, list(portable.load_runs(path)))[0]
        self.assertEqual(row["status"], "FAIL")
        self.assertEqual(row["utc"], "2026-01-01T08:00:00+00:00")
        self.assertNotIn(
            item["description"], (self.out / "Open Report.html").read_text(encoding="utf-8")
        )
        with (self.out / "Summary.csv").open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual(next(csv.DictReader(f))["Test"], "'=1+1")

    def test_local_editor(self):
        rows = history.save(self.out, list(portable.load_runs(EXAMPLES / "results.json")))
        server = manage.editor(self.out)
        self.addCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.shutdown)
        url = "http://" + server.address
        with urlopen(url, timeout=4) as page:
            self.assertIn(b'data-editor="on"', page.read())

        def post(route, data, origin=url):
            request = Request(
                url + route,
                json.dumps(data).encode(),
                {"Origin": origin, "Content-Type": "application/json"},
            )
            with urlopen(request, timeout=4) as response:
                return response.read()

        key = rows[0]["id"]
        edit = {"runs": {key: ""}, "name": "Build 5"}
        with self.assertRaises(HTTPError) as err:
            post("/groups", edit, "http://example.invalid")
        self.assertEqual(err.exception.code, 403)
        self.assertEqual(post("/groups", edit), b"Saved")
        self.assertEqual(self.read()[0]["group"], "Build 5")
        post("/delete", {"runs": {key: {"group": "Build 5", "status": "PASS", "exit": None}}})
        self.assertEqual(len(self.read()), 1)
        self.assertEqual(
            len(history.save(self.out, list(portable.load_runs(EXAMPLES / "results.json")))), 1
        )
