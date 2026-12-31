"""Store attempts and rebuild the offline exports."""

import argparse
import csv
import io
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
 id TEXT PRIMARY KEY, started_utc TEXT NOT NULL, test TEXT NOT NULL, status TEXT NOT NULL,
 reason TEXT, record TEXT NOT NULL CHECK(json_valid(record))
);
CREATE INDEX IF NOT EXISTS history ON runs(test,started_utc);
CREATE TABLE IF NOT EXISTS run_groups (
 run_id TEXT PRIMARY KEY REFERENCES runs(id), name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deleted_runs (id TEXT PRIMARY KEY);
CREATE VIEW IF NOT EXISTS grouped_runs AS
 SELECT r.*, date(r.started_utc,'localtime') AS local_date, coalesce(g.name,'') AS group_name
 FROM runs r LEFT JOIN run_groups g ON g.run_id=r.id;
CREATE VIEW IF NOT EXISTS steps AS
 SELECT r.id, s.key+1 AS position, s.value->>'name' AS step, s.value->>'status' AS status,
 s.value->>'time' AS elapsed FROM runs r, json_each(r.record,'$.steps') s;
CREATE VIEW IF NOT EXISTS clients AS
 SELECT r.id, c.value->>'id' AS player, c.value->>'role' AS role,c.value->>'result' AS result,
 c.value->>'path' AS route, c.value->>'fatal' AS failure,c.value AS detail
 FROM runs r, json_each(r.record,'$.clients') c;
CREATE VIEW IF NOT EXISTS checks AS
 SELECT r.id, c.value->>'round' AS round, c.value->>'category' AS category,c.value->>'owner' AS owner,
 c.value->>'field' AS field,c.value->>'expected' AS expected,c.value->>'actual' AS actual,
 c.value->>'status' AS status FROM runs r, json_each(r.record,'$.checks') c;
"""


def replace(path, text):
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False, newline=""
    ) as f:
        f.write(text)
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def assign_groups(db, changes):
    """Apply a selection atomically. A stale browser tab must not overwrite a newer edit."""
    for run_id, old_name, new_name in changes:
        if not all(isinstance(v, str) for v in (run_id, old_name, new_name)):
            raise ValueError("Invalid group selection.")
        name = new_name.strip()
        if name.casefold() == "ungrouped" or (new_name and not name):
            raise ValueError("Choose a group name or select Remove from group.")
        if len(name) > 80 or (name and not name.isprintable()):
            raise ValueError("Use up to 80 printable characters for a group name.")
        row = db.execute("SELECT group_name FROM grouped_runs WHERE id=?", (run_id,)).fetchone()
        if not row or row[0] != old_name:
            raise ValueError("A selected run changed. Refresh the page and select it again.")
        if name:
            db.execute(
                "INSERT INTO run_groups VALUES(?,?) ON CONFLICT(run_id) DO UPDATE SET name=excluded.name",
                (run_id, name),
            )
        else:
            db.execute("DELETE FROM run_groups WHERE run_id=?", (run_id,))


def delete_runs(db, selection):
    """Delete exactly the reviewed attempts, or roll back the entire selection."""
    for run_id, expected in selection.items():
        row = db.execute(
            """SELECT group_name,status,json_extract(record,'$.exit')
                          FROM grouped_runs WHERE id=?""",
            (run_id,),
        ).fetchone()
        if not row or expected != dict(zip(("group", "status", "exit"), row)):
            raise ValueError(
                "A selected run changed or was deleted. Refresh the page and select it again."
            )
        # A later batch summary or archive import must not recreate this attempt.
        db.execute("INSERT INTO deleted_runs(id) VALUES(?)", (run_id,))
        db.execute("DELETE FROM run_groups WHERE run_id=?", (run_id,))
        db.execute("DELETE FROM runs WHERE id=?", (run_id,))


def save(directory, records, archive=False, *, changes=(), deletions=None):
    directory.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(directory / "History.sqlite", timeout=20)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(SCHEMA)
        with db:
            db.execute("BEGIN IMMEDIATE")
            for r in records:
                if db.execute("SELECT 1 FROM deleted_runs WHERE id=?", (r["id"],)).fetchone():
                    continue
                # Re-import must not discard richer evidence after Gauntlet reuses a log folder.
                if archive:
                    old = db.execute("SELECT record FROM runs WHERE id=?", (r["id"],)).fetchone()
                    if old:
                        previous = json.loads(old[0])
                        if previous["iteration"]:
                            continue
                        if previous["status"] != "INCOMPLETE":
                            if r["status"] == "INCOMPLETE":
                                continue
                            # Gauntlet purges old log folders. Keep the original evidence when refreshing.
                            cached = {c["id"]: c for c in previous["clients"] if c["log"]}
                            if any(c["id"] in cached and not c["log"] for c in r["clients"]):
                                if previous["status"] != r["status"]:
                                    continue
                                r = previous
                                r["notes"] = [
                                    n
                                    for n in r["notes"]
                                    if not n.startswith("Multiple attempts found.")
                                ]
                                notice = "Archived client evidence. Gauntlet may have removed or replaced the original logs."
                                if notice not in r["notes"]:
                                    r["notes"].append(notice)
                db.execute(
                    """INSERT INTO runs VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                           started_utc=excluded.started_utc, test=excluded.test, status=excluded.status,
                           reason=excluded.reason, record=excluded.record""",
                    (
                        r["id"],
                        r["utc"],
                        r["test"],
                        r["status"],
                        r["reason"],
                        json.dumps(r, ensure_ascii=False),
                    ),
                )
        with db:
            db.execute("BEGIN IMMEDIATE")
            # Keep collected evidence even when an export is locked. Retry group edits as a unit.
            assign_groups(db, changes)
            if deletions:
                delete_runs(db, deletions)
            data = []
            for record, day, name in db.execute(
                """SELECT record,local_date,group_name FROM grouped_runs
                                                ORDER BY julianday(started_utc) DESC,id DESC"""
            ):
                item = json.loads(record)
                item.update(localDate=day, group=name)
                data.append(item)
            export(directory, data)
    finally:
        db.close()
    return data


def export(directory, data):
    buf = io.StringIO()
    writer = csv.writer(buf)

    def csv_cell(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    writer.writerow(
        [
            "Run ID",
            "Time UTC",
            "Test",
            "Status",
            "Runner",
            "Scenario",
            "Players",
            "Verified steps",
            "State checks passed",
            "State checks failed",
            "Reason",
            "Iteration",
            "Batch exit",
            "Local date",
            "Group",
            "Batch start UTC",
        ]
    )
    for r in data:
        counts = [
            sum(x["status"] == status for x in arr)
            for arr, status in [(r["steps"], "PASS"), (r["checks"], "PASS"), (r["checks"], "FAIL")]
        ]
        row = [
            r["id"],
            r["utc"],
            r["test"],
            r["status"],
            r["runner"],
            r["scenario"],
            r.get("count", ""),
            *counts,
            r["reason"],
            r["iteration"],
            r["exit"],
            r["localDate"],
            r["group"],
            r.get("batch", ""),
        ]
        writer.writerow(map(csv_cell, row))
    replace(directory / "Summary.csv", "\ufeff" + buf.getvalue())
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    replace(directory / "History.json", raw)
    template = (HERE / "dashboard.html").read_text(encoding="utf-8")
    replace(
        directory / "Open Report.html", template.replace("/*DATA*/", raw.replace("<", r"\u003c"))
    )


def main():
    import gauntlet

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", type=Path, default=HERE / "Reports", help="one archive directory per project"
    )
    parser.add_argument("--profile", choices=["gauntlet", "carnifall"], default="gauntlet")
    parser.add_argument(
        "--config", type=Path, help="Gauntlet map labels, markers and test descriptions"
    )
    parser.add_argument(
        "--project", type=Path, help="project directory or .uproject for the Carnifall profile"
    )
    parser.add_argument("--engine", type=Path, help="UE installation containing GauntletTemp/Logs")
    parser.add_argument("--logs", type=Path, help="explicit Gauntlet log root, overrides --engine")
    parser.add_argument("--since", type=int, help="batch start in Unix milliseconds")
    parser.add_argument(
        "--tests", help="comma-separated attempted test names, including namespaces"
    )
    parser.add_argument("--iteration", default="", help="repeat label, e.g. 1/3")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--code", type=int, help="batch exit code")
    mode.add_argument("--checkpoint", action="store_true", help="save one test before batch exit")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--input", type=Path, help="UTF-8 runner output instead of stdin")
    source.add_argument(
        "--import-existing", action="store_true", help="scan Carnifall recovery bundles"
    )
    source.add_argument(
        "--import-json", type=Path, help="import attempts from a portable JSON file"
    )
    args = parser.parse_args()
    tests = [x.strip() for x in (args.tests or "").split(",") if x.strip()]
    carnifall = args.profile == "carnifall"
    if args.tests is not None and not tests:
        parser.error("--tests needs at least one name")
    if carnifall and args.config:
        parser.error("Custom config applies to the gauntlet profile")
    if args.import_existing and not carnifall:
        parser.error("--import-existing requires --profile carnifall")
    if args.checkpoint and len(tests) != 1:
        parser.error("A checkpoint requires exactly one test")
    batch = bool(
        args.input or tests or args.checkpoint or args.code is not None or args.since is not None
    )
    if (args.import_existing or args.import_json) and batch:
        parser.error("Use only one import mode at a time")
    if batch and (not args.since or args.since < 0 or (args.code is None and not args.checkpoint)):
        parser.error("Supply --since in Unix milliseconds and --code or --checkpoint")
    if carnifall and batch and not tests:
        parser.error("Carnifall needs --tests")
    logs = args.logs or (args.engine / "GauntletTemp/Logs" if args.engine else None)
    records = []
    try:
        if args.import_json:
            from portable import load_runs

            records = list(load_runs(args.import_json))
        elif batch or args.import_existing:
            from contextlib import ExitStack

            with ExitStack() as stack:
                lines = ()
                if batch:
                    lines = (
                        stack.enter_context(args.input.open(encoding="utf-8-sig", errors="replace"))
                        if args.input
                        else sys.stdin
                    )
                if carnifall:
                    from profiles.carnifall import collect

                    if not args.project or not args.project.exists():
                        parser.error(
                            "Supply an existing Carnifall --project directory or .uproject"
                        )
                    project = args.project.parent if args.project.is_file() else args.project
                    if not logs:
                        parser.error("Supply --engine or --logs for Carnifall")
                    names = [x.split(".")[-1] for x in tests]
                    records = list(
                        collect(
                            project,
                            logs,
                            (args.since or 0) / 1000,
                            names,
                            args.code,
                            args.iteration,
                            lines,
                        )
                    )
                else:
                    records = list(
                        gauntlet.collect(
                            lines,
                            args.since,
                            tests,
                            args.code,
                            args.iteration,
                            logs,
                            gauntlet.load_config(args.config),
                        )
                    )
        data = save(args.out, records, args.import_existing)
    except (TypeError, ValueError, OSError, OverflowError, sqlite3.Error) as error:
        parser.error(str(error))
    for r in records:
        print(f"  {r['status']}  {r['test']}  {r['reason']}"[:230])
    print(f"History ({len(data)} runs): {args.out / 'Open Report.html'}")


if __name__ == "__main__":
    main()
