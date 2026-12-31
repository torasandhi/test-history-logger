import csv
import datetime as dt
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from history import main, save
from profiles.carnifall import collect, evidence, finish_client, inspect_log


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.logs = self.root / "Logs"
        self.test = "AllReadyTravelTest"
        self.rid = "RecoveryHostFailoverTest-20261222-100000-abcde123"

    def log(self, role, text, idx=0):
        f = (
            self.logs
            / ("CarnifallTests." + self.test + "_(Win64_Development_Client)")
            / ("Client_" + str(idx))
            / "ClientOutput.log"
        )
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("LogInit: Command Line: -CFRole=" + role + "\n" + text, encoding="utf-8")
        return f

    def batch(self, tests, code, lines, t=1):
        return list(collect(self.root, self.logs, t, tests, code, "1/1", lines))

    def test_route_and_repeat(self):
        for idx, role in enumerate(["Host", "Joiner"]):
            self.log(
                role,
                "\n".join(
                    "LogWorld: Bringing World /Game/" + m + " up for play"
                    for m in ["L_MainMenu", "L_Lobby", "L_Loading", "L_Gameplay_Level_1"]
                )
                + "\nLogTemp: Display: CFTEST_PASS: reached Gameplay with 2 players\nLogTemp: Error: nonfatal\nLogTemp: Error: nonfatal",
                idx,
            )
        lines = ["Test CarnifallTests.AllReadyTravelTest Result: Passed"]
        a = self.batch([self.test], 0, lines)
        self.assertEqual(a[0]["status"], "PASS")
        for c in a[0]["clients"]:
            self.assertEqual(c["result"], "Verified")
            self.assertEqual(c["issues"][0]["count"], 2)
            self.assertEqual([s["status"] for s in c["route"]], ["Observed"] * 3 + ["Verified"])
        directory = self.root / "reports"
        save(directory, a)
        save(directory, a)
        save(directory, self.batch([self.test], 0, lines, 2))
        db = sqlite3.connect(directory / "History.sqlite")
        try:
            self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM clients").fetchone()[0], 4)
        finally:
            db.close()

    def test_checkpoint_then_batch_summary(self):
        folder = self.root / "reports"

        def report(tests, output, *mode):
            args = [
                "history.py",
                "--profile",
                "carnifall",
                "--project",
                str(self.root),
                "--engine",
                str(self.root),
                "--out",
                str(folder),
                "--since",
                "1735662600123",
                "--iteration",
                "1/2",
                "--tests",
                tests,
                *mode,
            ]
            with (
                patch("sys.argv", args),
                patch("sys.stdin", io.StringIO(output)),
                patch("sys.stdout", io.StringIO()),
            ):
                main()
            data = json.loads((folder / "History.json").read_text(encoding="utf-8"))
            self.assertEqual(len(data), len({r["test"] for r in data}))
            return {r["test"]: r for r in data}

        first = "CarnifallTests.CreateSessionTest"
        second = "CarnifallTests.TwoPlayerJoin"
        passed = first + " (Win64 Development Client) result=Passed\n"
        failed = second + " (Win64 Development Client) result=Failed\n"
        row = report(first, passed, "--checkpoint")["CreateSessionTest"]
        self.assertEqual((row["status"], row["exit"], row["iteration"]), ("PASS", None, "1/2"))
        self.assertIn(row["id"], (folder / "Open Report.html").read_text(encoding="utf-8"))
        save(folder, [], changes=[(row["id"], "", "Mid-batch")])
        report(second, passed + failed, "--checkpoint")
        # Reopen from SQLite before any final batch report.
        saved = save(folder, [])
        self.assertEqual(len(saved), 2)
        self.assertEqual({r["status"] for r in saved}, {"PASS", "FAIL"})
        self.assertTrue(all(r["exit"] is None and r["batch"] == row["batch"] for r in saved))
        late = "Terminating Test " + second + " due to timeout\n"
        final = report(first + "," + second, passed + failed + late, "--code", "152")
        self.assertEqual({r["id"] for r in saved}, {r["id"] for r in final.values()})
        self.assertEqual(final["CreateSessionTest"]["group"], "Mid-batch")
        self.assertEqual(final["TwoPlayerJoin"]["reason"], "timeout")
        self.assertTrue(all(r["exit"] == 152 for r in final.values()))

    def test_group_history_and_dates(self):
        rows = self.batch([self.test, "FindJoinTest"], 0, [], 1735662600)
        later = self.batch([self.test], 0, [], 1735749000)
        self.assertEqual(rows[0]["batch"], rows[1]["batch"])
        self.assertNotEqual(rows[0]["batch"], later[0]["batch"])
        folder = self.root / "reports"
        initial = save(folder, rows)
        local_day = dt.datetime.fromtimestamp(1735662600).date().isoformat()
        self.assertEqual({r["localDate"] for r in initial}, {local_day})
        self.assertTrue(all(r["group"] == "" for r in initial))
        save(folder, [], changes=[(r["id"], "", "Iteration 1") for r in rows])
        save(folder, rows, archive=True)
        data = save(folder, rows + later)
        self.assertEqual([r["group"] for r in data], ["", "Iteration 1", "Iteration 1"])
        self.assertEqual([r["iteration"] for r in data], ["1/1"] * 3)
        self.assertEqual(len({r["localDate"] for r in data}), 2)
        changes = [
            (rows[0]["id"], "Iteration 1", "Iteration 2"),
            (rows[1]["id"], "Iteration 1", ""),
        ]
        updated = save(folder, [], changes=changes)
        self.assertEqual(
            {r["id"]: r["group"] for r in updated},
            {rows[0]["id"]: "Iteration 2", rows[1]["id"]: "", later[0]["id"]: ""},
        )
        self.assertEqual(json.loads((folder / "History.json").read_text(encoding="utf8")), updated)
        with (folder / "Summary.csv").open(encoding="utf-8-sig", newline="") as f:
            saved = {r["Run ID"]: r for r in csv.DictReader(f)}
        self.assertEqual(saved[rows[0]["id"]]["Group"], "Iteration 2")
        self.assertEqual(saved[rows[0]["id"]]["Local date"], local_day)
        self.assertEqual(saved[rows[0]["id"]]["Batch start UTC"], rows[0]["batch"])

    def test_group_conflicts_and_export_errors(self):
        rows = self.batch([self.test, "FindJoinTest"], 0, [])
        folder = self.root / "reports"
        first, second = [r["id"] for r in rows]
        before = save(folder, rows, changes=[(second, "", "Original")])
        with self.assertRaises(ValueError):
            save(folder, [], changes=[(first, "", "New"), (second, "", "New")])
        for name in ["x" * 81, "bad\nname", "  ", "Ungrouped"]:
            with self.assertRaises(ValueError):
                save(folder, [], changes=[(first, "", name)])
        with self.assertRaises(ValueError):
            save(folder, [], changes=[("unknown", "", "New")])
        with (
            patch("history.export", side_effect=PermissionError("locked CSV")),
            self.assertRaises(PermissionError),
        ):
            save(folder, [], changes=[(first, "", "New")])
        self.assertEqual(save(folder, []), before)

    def test_delete_selected_only_and_keep_deleted_on_reimport(self):
        folder = self.root / "reports"
        original = self.log("Host", "CFTEST_PASS: done")
        rows = self.batch([self.test, "FindJoinTest"], None, [])
        other = self.batch([self.test], 0, [], 2)
        before = save(
            folder, rows + other, changes=[(r["id"], "", "Baseline") for r in [rows[0], other[0]]]
        )
        selection = {
            r["id"]: {"group": r["group"], "status": r["status"], "exit": r["exit"]}
            for r in before
            if r["id"] != other[0]["id"]
        }
        expected = [r for r in before if r["id"] == other[0]["id"]]
        self.assertEqual(save(folder, [], deletions=selection), expected)
        self.assertTrue(original.is_file())
        self.assertEqual(json.loads((folder / "History.json").read_text(encoding="utf8")), expected)
        with (folder / "Summary.csv").open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual([r["Run ID"] for r in csv.DictReader(f)], [other[0]["id"]])
        html = (folder / "Open Report.html").read_text(encoding="utf8")
        for key in selection:
            self.assertNotIn(key, html)
        self.assertEqual(save(folder, self.batch([self.test, "FindJoinTest"], 152, [])), expected)
        self.assertEqual(save(folder, rows, archive=True), expected)
        self.assertEqual(len(save(folder, self.batch([self.test], 0, [], 3))), 2)

    def test_delete_selection_rolls_back_on_conflict_or_locked_export(self):
        folder = self.root / "reports"
        rows = self.batch([self.test, "FindJoinTest"], None, [])
        before = save(folder, rows)
        selection = {
            r["id"]: {"group": r["group"], "status": r["status"], "exit": r["exit"]} for r in before
        }
        last = before[-1]["id"]
        for invalid in [
            dict(selection, unknown={}),
            {**selection, last: None},
            {**selection, last: {**selection[last], "group": "Other"}},
            {**selection, last: {**selection[last], "exit": 152}},
        ]:
            with self.assertRaises(ValueError):
                save(folder, [], deletions=invalid)
            self.assertEqual(save(folder, []), before)
        with (
            patch("history.export", side_effect=PermissionError("locked CSV")),
            self.assertRaises(PermissionError),
        ):
            save(folder, [], deletions=selection)
        self.assertEqual(save(folder, []), before)
        self.assertEqual(save(folder, [], deletions=selection), [])
        self.assertEqual(save(folder, []), [])

    def test_group_exports_are_escaped(self):
        rows = self.batch([self.test], 0, [])
        name = "=1+</script><script>alert(7)</script>"
        save(self.root, rows, changes=[(rows[0]["id"], "", name)])
        self.assertNotIn(name, (self.root / "Open Report.html").read_text(encoding="utf8"))
        with (self.root / "Summary.csv").open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual(next(csv.DictReader(f))["Group"], "'" + name)

    def test_partial_suite_and_timeout(self):
        self.log(
            "Joiner",
            "LogLoad: Took 0.06 seconds to LoadMap(/Game/L_MainMenu)\nLogLoad: LoadMap: /Game/L_Lobby",
        )
        rows = self.batch(
            [self.test, "FindJoinTest", "CreateSessionTest"],
            1,
            [
                "CarnifallTests.AllReadyTravelTest (Win64 Development Client) result=TimedOut",
                "CarnifallTests.FindJoinTest result=Passed",
            ],
        )
        self.assertEqual([r["status"] for r in rows], ["FAIL", "PASS", "INCOMPLETE"])
        self.assertEqual(rows[0]["clients"][0]["result"], "Missing")
        self.assertEqual(rows[0]["clients"][1]["missing"], ["Lobby", "Gameplay"])
        self.assertEqual(self.batch([self.test], 0, [], 9999999999)[0]["status"], "INCOMPLETE")

    def test_failed_map_overrides_zero_exit(self):
        self.log(
            "Host",
            "LogLoad: Error: Failed to enter /Game/GameDesign/Levels/L_Lobby: Failed to load package\nLogWindows: Error: Fatal error!",
        )
        r = self.batch([self.test], 0, ["CarnifallTests.AllReadyTravelTest result=Passed"])[0]
        self.assertEqual((r["status"], r["runner"], r["exit"]), ("FAIL", "PASS", 0))
        self.assertIn("Failed to enter", r["reason"])
        self.assertEqual(len(r["clients"][0]["markers"]), 2)

    def test_initialization_timeout(self):
        path = self.log("Host", "Process exited before log file created")
        lines = [
            "CarnifallTests.AllReadyTravelTest result=TimedOut",
            "Terminating Test CarnifallTests.AllReadyTravelTest (Win64 Development Client) due to maximum duration of 180 seconds.",
            "# Test Summary: CarnifallTests.AllReadyTravelTest",
            "#### Client failed: Engine initialization failed (TimeOut, ExitCode=-1)",
            "* Log: " + str(path),
        ]
        r = self.batch([self.test], 152, lines)[0]
        self.assertEqual(r["clients"][0]["result"], "Failed")
        self.assertEqual(r["clients"][1]["result"], "Missing")
        self.assertIn("Engine initialization failed", r["reason"])
        self.assertTrue(any("180 seconds" in line for line in r["notes"]))

    def test_rejection_is_expected(self):
        f = self.log(
            "RejectedJoiner",
            "LogWorld: Bringing World /Game/L_MainMenu up for play\nCFTEST_PASS: Full room has no open slots",
        )
        _, c = inspect_log(f)
        finish_client(c, "FullRoomTest")
        self.assertEqual(c["result"], "Verified")

    def test_state_mismatch_and_exact_log_id(self):
        self.test = "RecoveryHostFailoverTest"
        folder = self.root / "Saved/GauntletRecovery" / self.rid
        folder.mkdir(parents=True)
        (folder / "results.json").write_text(
            json.dumps(
                {
                    "case": {"players": 2, "status": "PASS"},
                    "stepResults": [{"step": "Lobby", "status": "PASS", "at": 10}],
                }
            )
        )
        (folder / "state-checks.json").write_text(
            json.dumps(
                [
                    {
                        "checks": [
                            {
                                "field": "Ammo",
                                "owner": "P1",
                                "actual": "4",
                                "expected": "5",
                                "status": "FAIL",
                            }
                        ]
                    }
                ]
            )
        )
        self.log("Client", f"-CFTestDirectory={self.rid[:-1]}f -CFTestPlayer=P1\nCFTEST_FAIL stale")
        data = self.batch(
            [self.test],
            0,
            [
                "Recovery Gauntlet evidence: " + self.rid,
                "CFGAUNTLET Injected process crash: P0",
                "CarnifallTests.RecoveryHostFailoverTest result=Passed",
            ],
        )[0]
        self.assertEqual(data["clients"][0]["result"], "Injected exit")
        self.assertEqual(data["clients"][1]["result"], "Missing")
        self.assertEqual(data["status"], "FAIL")
        self.assertIn("Ammo expected 5, got 4", data["reason"])

    def test_malformed_and_html(self):
        f = self.root / "results.json"
        f.write_text("{")
        r = evidence(self.root, "RecoveryTest", self.rid, "2026-01-01", [])
        self.assertEqual(r["status"], "INCOMPLETE")
        self.assertTrue(any("unreadable" in s for s in r["notes"]))
        r["notes"].append("</script><script>alert(7)</script>")
        save(self.root, [r])
        self.assertNotIn(
            "</script><script>", (self.root / "Open Report.html").read_text(encoding="utf-8")
        )


if __name__ == "__main__":
    unittest.main()
