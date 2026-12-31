"""Optional adapter for the Carnifall menu controllers and recovery bundles."""

import datetime as dt
import json
import os
import re
from pathlib import Path

import evidence as shared
from evidence import blank, brief, client

UTC = dt.UTC
DESCRIPTIONS = json.loads(Path(__file__).with_name("descriptions.json").read_text(encoding="utf-8"))

# Tests using the menu controllers have different end points and participant roles.
NORMAL = {
    "CreateSessionTest": (1, "Host creates a session and reaches the lobby."),
    "TwoPlayerJoin": (2, "Direct lobby. Client sees two players."),
    "FindJoinTest": (2, "Both players join one lobby with unique slots."),
    "WrongRoomCodeTest": (2, "Host stays alone. Wrong code returns no session."),
    "FullRoomTest": (5, "Four players join. Fifth player is rejected."),
    "ReadyToggleTest": (2, "Host and client observe ready then unready."),
    "LobbyRejoinTest": (2, "Client leaves and rejoins unready with a slot."),
    "AllReadyTravelTest": (2, "Both players travel from the lobby to gameplay."),
    "FourPlayerReadyTravelTest": (4, "All four players reach gameplay."),
    "GameplayStartupTest": (2, "Verify initialized gameplay and the expected roster."),
    "DelayedTravelTest": (2, "Both reach gameplay with 750 ms client delay."),
}
TRAVEL = {
    "AllReadyTravelTest",
    "FourPlayerReadyTravelTest",
    "GameplayStartupTest",
    "DelayedTravelTest",
}
RUN = re.compile(r"(Recovery\w+?)-(\d{8}-\d{6})-([0-9a-fA-F]{8})")
TAG = re.compile(r"CFTEST_PASS:|CFTEST_FAIL\b|CFTEST_FULL_LOBBY|" + shared.ERROR_TAG, re.IGNORECASE)


def read(path, default, notes):
    if not path.is_file():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, type(default)):
            return data
        notes.append(f"{path.name} has an unexpected format")
    except (ValueError, OSError) as error:
        notes.append(f"{path.name} unreadable ({type(error).__name__})")
    return default


def stage(name, gameplay=False):
    name = name.rsplit("/", 1)[-1].split(".")[0].split("?")[0]
    if name == "L_MainMenu":
        return "Main menu"
    if name == "L_Lobby":
        return "Lobby"
    if gameplay or name.startswith(("L_Gameplay", "L_Level")):
        return "Gameplay"
    if name == "L_Loading":
        return "Loading"
    return name


def metadata(line, c):
    if found := re.search(r"-CFTestPlayer=(P\d+)", line):
        c["id"] = found[1]
    if found := re.search(r"-CF(?:Test)?Role=(\w+)", line):
        c["role"] = found[1]
    if found := RUN.search(line):
        return found.group()


def inspect_log(path):
    def is_pass(msg):
        return bool(
            re.match("CFTEST_(?:PASS|FULL_LOBBY)", msg, re.IGNORECASE) or shared.EXIT_OK.match(msg)
        )

    return shared.inspect_log(path, stage, TAG, is_pass, metadata, "CFTestPlayer=")


def observe(c, state, at, source):
    if not state:
        return
    if state.get("error"):
        c["fatal"] = brief(state["error"])
    mode = {0: "Standalone", 1: "Dedicated", 2: "Listen host", 3: "Client"}.get(
        state.get("netMode"), ""
    )
    version = state.get("checkpointVersion", 0)
    rec = state.get("recoveryState", "")
    level = state.get("map", "")
    if not level:
        return
    if not c["role"] and mode in ("Listen host", "Client"):
        c["role"] = mode + " (first seen)"
    event = {
        "name": stage(level, state.get("gameplay")),
        "map": level,
        "mode": mode,
        "roster": len(state.get("players") or []),
        "recovery": rec,
        "version": version,
    }
    if c["samples"] and all(c["samples"][-1][k] == v for k, v in event.items()):
        return
    event.update(time=at, source=source)
    c["samples"].append(event)


def finish_client(c, test):
    shared.finish_client(
        c, lambda text: text.startswith(("CFTEST_PASS:", "TEST COMPLETE. EXIT CODE: 0"))
    )
    if test not in NORMAL:
        return
    role = c["role"]
    required = ["Main menu", "Lobby"]
    if test == "TwoPlayerJoin":
        required = ["Lobby"]
    if test in TRAVEL:
        required.append("Gameplay")
    if role == "RejectedJoiner" or (test == "WrongRoomCodeTest" and role == "Joiner"):
        required = ["Main menu"]
    if test == "LobbyRejoinTest" and role == "Joiner":
        required += ["Main menu", "Lobby"]
    j = 0
    for step in c["path"]:
        if j < len(required) and step == required[j]:
            j += 1
    c["missing"] = required[j:]
    c["expected"] = required
    flags = [m["text"] for m in c["markers"] if m["status"] == "PASS"]
    if test in ("CreateSessionTest", "TwoPlayerJoin"):
        confirmed = any("TEST COMPLETE. EXIT CODE:" in text for text in flags)
    else:
        confirmed = any("CFTEST_PASS:" in text for text in flags)
    if confirmed and not c.get("fatal"):
        c["result"] = "Verified" if not c["missing"] else "Marker only"


def check_data(folder, record):
    reports = read(folder / "state-checks.json", [], record["notes"])
    for i, report in enumerate(reports, 1):
        for check in report.get("checks", []):
            item = {
                k: brief(check.get(k, ""))
                for k in (
                    "category",
                    "owner",
                    "field",
                    "expected",
                    "actual",
                    "status",
                    "tolerance",
                    "note",
                )
            }
            item["round"] = i
            record["checks"].append(item)
    if reports and not record["checks"]:
        record["notes"].append("No detailed state checks in report")
    # HTTP failures and permission changes provide context, not standalone verdicts.
    for event in read(folder / "http.json", [], record["notes"]):
        path = event.get("path", "")
        status = event.get("status", 0)
        if not (
            path.endswith("/claim") or event.get("claimCohort") or status >= 400 or status <= 0
        ):
            continue
        route = re.sub(r"/matches/[^/]+", "/matches/…", path.split("?")[0])
        info = f"{event.get('process', '?')} · {event.get('method', '')} {route} · {status}"
        if path.endswith("/claim"):
            info += " · granted" if event.get("granted") else " · not granted"
        if event.get("claimCohort"):
            info += " · concurrent cohort"
        key = brief(info)
        record["http"][key] = record["http"].get(key, 0) + 1


def evidence(
    folder, test, key, utc, logs, runner="", exit_code=None, iteration="", crashes=(), diagnostic=""
):
    r = blank(test, key, utc)
    notes = r["notes"]
    normal = test in NORMAL
    r.update(runner=runner, iteration=iteration, exit=exit_code)
    clients = {c["id"]: c for c in logs}
    case = {}
    failure = {}
    results = {}
    if normal:
        count, description = NORMAL[test]
        r["requirements"] = [description]
    else:
        count = 0
    if folder:
        r["folder"] = str(folder)
        results = read(folder / "results.json", {}, notes)
        case = results.get("case") or {}
        params = read(folder / "parameters.json", {}, notes) or results.get("parameters", {})
        failure = read(folder / "failure-snapshot.json", {}, notes)
        r["requirements"] = results.get("passRequirements") or read(
            folder / "requirements.json", [], notes
        )
        count = case.get("players") or params.get("players") or 0
        r["scenario"] = case.get("status", "")
        r["utc"] = case.get("startedUtc") or utc
        for src, fields in [
            (
                case,
                [
                    "preferred",
                    "phase",
                    "recoverySeconds",
                    "gameplayRestorationSeconds",
                    "duplicateValidPermissionsObserved",
                ],
            ),
            (params, ["pktLag", "pktLoss", "recoveryStepTimeout", "maxDuration"]),
            (results, ["backendRequestBodyBytes", "backendResponseBodyBytes"]),
        ]:
            for k in fields:
                if k in src and src[k] not in ("", [], None):
                    r["metrics"][k] = src[k]
        sample = read(folder / "game-connections.json", [], notes)
        steps = results.get("stepResults") or []
        base = min(
            (a["at"] for a in sample + steps if isinstance(a.get("at"), (int, float))), default=0
        )

        def elapsed(row):
            return f"+{row['at'] - base:.2f}s" if isinstance(row.get("at"), (int, float)) else ""

        for item in steps:
            r["steps"].append(
                {
                    "name": brief(item.get("step")),
                    "status": item.get("status", ""),
                    "time": elapsed(item),
                }
            )
        for index, item in enumerate(sample):
            state = item.get("state", {})
            pid = state.get("player")
            if pid:
                observe(
                    clients.setdefault(pid, client(pid)),
                    state,
                    elapsed(item),
                    f"game-connections.json [{index}]",
                )
        for f in sorted(folder.glob("P*.status.json")):
            pid = f.name.split(".")[0]
            observe(clients.setdefault(pid, client(pid)), read(f, {}, notes), "Final", f.name)
        for item in failure.get("players", []):
            pid = item["player"]
            c = clients.setdefault(pid, client(pid))
            if item.get("expectedCrash") and item.get("exited"):
                c["expectedCrash"] = True
            if item.get("exited") and not item.get("expectedCrash"):
                c["fatal"] = pid + " exited unexpectedly"
            observe(c, item.get("state"), "Failure", "failure-snapshot.json")
        check_data(folder, r)
        if case.get("currentStep") and case.get("currentStep") != case.get("lastCompletedStep"):
            r["steps"].append(
                {"name": brief(case["currentStep"]), "status": "UNCONFIRMED", "time": ""}
            )
    for pid in crashes:
        clients.setdefault(pid, client(pid))["expectedCrash"] = True
    for i in range(count):
        pid = "P" + str(i)
        clients.setdefault(pid, client(pid))
    reason = brief(case.get("error") or failure.get("error"))
    hit = re.match(r"(P\d+) exited unexpectedly", reason)
    if hit and hit[1] in clients:
        clients[hit[1]]["fatal"] = reason
    for c in sorted(clients.values(), key=lambda c: int(c["id"][1:])):
        finish_client(c, test)
        r["clients"].append(c)
    r["count"] = count or len(clients)
    if normal:
        for step in ["Main menu", "Lobby", "Gameplay"]:
            needed = [c for c in r["clients"] if step in c["expected"]]
            if not needed:
                continue
            done = sum(1 for c in needed if step not in c["missing"])
            r["steps"].append(
                {
                    "name": f"{step} · {done}/{len(needed)} required players in order",
                    "status": "OBSERVED" if done == len(needed) else "UNCONFIRMED",
                    "time": "",
                }
            )
        if test not in ("CreateSessionTest", "TwoPlayerJoin"):
            confirmed = sum(c["result"] in ("Verified", "Marker only") for c in r["clients"])
            r["steps"].append(
                {
                    "name": f"CFTEST_PASS · {confirmed}/{count} players",
                    "status": "PASS" if confirmed == count else "UNCONFIRMED",
                    "time": "",
                }
            )
    if not r["steps"]:
        notes.append("No recorded Gauntlet step list for this run.")
    if any(c["issues"] for c in r["clients"]):
        notes.append(
            "Expand players for grouped diagnostics. Log errors alone do not determine the test verdict."
        )
    if any(c["result"] == "Missing" for c in r["clients"]):
        notes.append("Some players have no evidence. They may not have launched.")
    if any(c.get("missing") for c in r["clients"]):
        notes.append("Some expected map transitions were not captured in order.")
    if any(s["status"] == "UNCONFIRMED" for s in r["steps"]):
        notes.append("At least one milestone is unconfirmed.")
    if not normal and not r["scenario"]:
        notes.append("No final scenario result.")
    if not runner:
        notes.append("No separate Gauntlet verdict recorded.")
    failcheck = next((x for x in r["checks"] if x["status"] == "FAIL"), None)
    failplayer = next((c for c in r["clients"] if c.get("fatal")), None)
    if not reason and failcheck:
        reason = f"{failcheck['owner']} {failcheck['field']} expected {failcheck['expected']}, got {failcheck['actual']}"
    if not reason and failplayer:
        affected = ", ".join(c["id"] for c in r["clients"] if c.get("fatal") == failplayer["fatal"])
        reason = affected + " · " + failplayer["fatal"]
    if not reason and case.get("duplicateValidPermissionsObserved", 0):
        reason = "Overlapping hosting permissions recorded"
    if not reason and any(
        x.get("failedChecks", 0) > 0 for x in results.get("stateVerificationSummary", [])
    ):
        reason = "Restoration checks failed"
    if (
        reason
        or runner == "FAIL"
        or r["scenario"] == "FAIL"
        or any(s["status"] == "FAIL" for s in r["steps"])
    ):
        r["status"] = "FAIL"
        if runner == "PASS":
            notes.append("Gauntlet reported a pass, but the captured failure takes precedence.")
        r["reason"] = reason or diagnostic or "Gauntlet reported failure without a specific reason."
        r["steps"].append({"name": r["reason"], "status": "FAIL", "time": ""})
    elif runner == "PASS" or (r["scenario"] == "PASS" and not runner and exit_code in (0, None)):
        r["status"] = "PASS"
    else:
        r["reason"] = diagnostic or "No final test verdict was recorded."
    if diagnostic and diagnostic != r["reason"]:
        notes.append("Runner: " + diagnostic)
    if exit_code not in (None, 0):
        notes.append(f"Batch returned exit code {exit_code}. This applies to the entire selection.")
    return r


def parse_output(lines, tests):
    results = {}
    errors = {}
    kills = {}
    ids = set()
    active = None
    summary = None
    failed_role = ""
    role_errors = {}
    for line in lines:
        if m := re.search(r"# Test Summary: (?:CarnifallTests\.)?(\w+)", line):
            summary = m[1]
            failed_role = ""
        if summary and "#### Client failed:" in line:
            failed_role = brief(line.split("#### Client failed:")[-1])
        if failed_role and "* Log:" in line:
            path = line.split("* Log:")[-1].strip().strip('"')
            role_errors[os.path.normcase(path)] = failed_role
            failed_role = ""
        if m := re.search(r"Terminating Test CarnifallTests\.(\w+) .*?due to (.+)", line):
            errors[m[1]] = brief(m[2])
        if "Recovery Gauntlet evidence:" in line and (m := RUN.search(line)):
            ids.add(m.group())
            active = m[1]
        if active and (m := re.search(r"CFGAUNTLET Injected process crash: (P\d+)", line)):
            kills.setdefault(active, []).append(m[1])
        if active and "CFGAUNTLET FAIL:" in line:
            errors[active] = brief(line.split("CFGAUNTLET FAIL:")[-1])
        if not (
            m := re.search(
                r"\bresult\s*[:=]\s*(Passed|Failed|TimedOut|Cancelled|Invalid|Skipped|NotRun)\b",
                line,
                re.IGNORECASE,
            )
        ):
            continue
        name = next(
            (
                name
                for name in tests
                if re.search(r"\b" + re.escape(name) + r"\b", line[: m.start()])
            ),
            None,
        )
        if not name:
            continue
        code = m[1].lower()
        results[name] = {"passed": "PASS", "notrun": "INCOMPLETE", "skipped": "INCOMPLETE"}.get(
            code, "FAIL"
        )
        if code not in ["passed", "failed"]:
            errors.setdefault(name, "Gauntlet reported " + m[1])
        if active == name:
            active = None
    return results, errors, kills, ids, role_errors


def logs_by_run(root, since, tests):
    normal = {}
    recovery = {}
    if not root.is_dir():
        return normal, recovery
    for entry in root.glob("CarnifallTests.*"):
        test = entry.name.split(".", 1)[-1].split("_")[0]
        if tests and test not in tests:
            continue
        for path in sorted(entry.rglob("ClientOutput.log")):
            if path.stat().st_mtime < since:
                continue
            try:
                run_id, c = inspect_log(path)
            except OSError as e:
                print("Could not inspect", path.name, e)
                continue
            if run_id:
                if c["id"] and run_id.startswith(test + "-"):
                    recovery.setdefault(run_id, []).append(c)
            elif test in NORMAL:
                normal.setdefault(test, []).append(c)
    for logs in normal.values():
        logs.sort(key=lambda c: (c["role"] != "Host", c["role"] == "RejectedJoiner", c["log"]))
        next_client = 1
        for i, c in enumerate(logs):
            if c["role"] == "Host" or (not c["role"] and i == 0):
                c["id"] = "P0"
            else:
                c["id"] = f"P{next_client}"
                next_client += 1
            if not c["role"]:
                c["role"] = "Host" if i == 0 else "Client"
    return normal, recovery


def collect(project, logroot, since=0, tests=(), code=None, iteration="", output=()):
    verdicts, errors, kills, ids, role_errors = parse_output(output, tests)
    normal, logs = logs_by_run(logroot, since, tests)
    root = project / "Saved" / "GauntletRecovery"
    folders = {}
    if root.is_dir():
        for folder in sorted(root.iterdir()):
            m = RUN.fullmatch(folder.name)
            if not m or not folder.is_dir():
                continue
            if tests and m[1] not in tests:
                continue
            if since and folder.name not in ids and folder.stat().st_ctime < since:
                continue
            folders.setdefault(m[1], []).append(folder)
    for test in tests or sorted(folders):
        sources = folders.get(test) or [None]
        for folder in sources:
            runner = verdicts.get(test, "") if len(sources) == 1 else ""
            diagnostic = errors.get(test, "")
            if folder:
                key = folder.name
                date = dt.datetime.strptime(RUN.fullmatch(key)[2], "%Y%m%d-%H%M%S").replace(
                    tzinfo=UTC
                )
                clients = logs.get(key, [])
            else:
                date = dt.datetime.fromtimestamp(since, UTC)
                key = f"{test}-{date.strftime('%Y%m%d-%H%M%S-%f')}"
                clients = normal.get(test, [])
            for c in clients:
                problem = role_errors.get(os.path.normcase(c["log"]))
                if problem and not c.get("fatal") and c["id"] not in kills.get(test, []):
                    c["runnerIssue"] = problem
                    if runner == "FAIL":
                        c["fatal"] = problem
            if tests and not runner and len(tests) == 1 and code and not folder:
                diagnostic = (
                    diagnostic
                    or f"Automation exited with code {code} before a test verdict was captured."
                )
            try:
                record = evidence(
                    folder,
                    test,
                    key,
                    date.isoformat(),
                    clients,
                    runner,
                    code,
                    iteration,
                    kills.get(test, ()),
                    diagnostic,
                )
                if tests and test in NORMAL and not any(c["path"] or c["markers"] for c in clients):
                    staged = project / "Saved/StagedBuilds"
                    files = list(staged.glob("*/Carnifall/Binaries/Win64/Carnifall*.exe"))
                    if files and all("shipping" in f.name.lower() for f in files):
                        record["notes"].append(
                            "Only Shipping executables found in the staging folders. Verify which build Gauntlet launched. Use a staged Development build for controller tests."
                        )
                if tests and len(sources) > 1:
                    record["notes"].append(
                        "Multiple attempts found. Batch verdict not assigned to an individual attempt."
                    )
            except (KeyError, TypeError, ValueError, AttributeError, OSError) as exc:
                record = blank(test, key, date.isoformat())
                record["reason"] = "Evidence could not be parsed: " + brief(exc)
            if tests and since:
                record["batch"] = dt.datetime.fromtimestamp(since, UTC).isoformat()
            record["description"] = DESCRIPTIONS.get(test, "")
            yield record
