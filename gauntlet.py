"""Read Gauntlet run summaries and optional Unreal client artifacts."""

import datetime as dt
import json
import re

from evidence import (
    ERROR_TAG,
    EXIT_OK,
    blank,
    brief,
    client,
    finish_client,
    inspect_log,
)

NAME = r"[\w-]+(?:\.[\w-]+)*"
RESULT = re.compile(
    rf"(?<![\w.-])(?P<test>{NAME})(?:\s+\([^)]*\))?\s+result\s*[:=]\s*"
    r"(?P<result>Passed|Failed|TimedOut|Cancelled|Invalid|Skipped|NotRun)\b",
    re.IGNORECASE,
)
START = re.compile(rf"\bStarting Test (?P<test>{NAME})", re.IGNORECASE)
STOP = re.compile(rf"\bTerminating Test (?P<test>{NAME})\b.*?\bdue to (.+)", re.IGNORECASE)


def load_config(path):
    if not path:
        return {}
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(config, dict) or set(config) - {"maps", "tests", "passMarker", "failMarker"}:
        raise ValueError("Use maps, tests, passMarker or failMarker in the config.")
    maps = config.get("maps", {})
    tests = config.get("tests", {})
    if not isinstance(maps, dict) or not all(isinstance(x, str) and x for x in maps.values()):
        raise ValueError("maps must map level names to non-empty strings.")
    if not isinstance(tests, dict):
        raise TypeError("tests must be an object keyed by test name.")
    for name, spec in tests.items():
        if not isinstance(spec, dict) or set(spec) - {"description", "players", "route"}:
            raise ValueError(f"{name} accepts description, players and route.")
        players = spec.get("players", 1)
        route = spec.get("route", [])
        if (
            type(players) is not int
            or not 1 <= players <= 1024
            or not isinstance(spec.get("description", ""), str)
            or not isinstance(route, list)
            or not all(isinstance(x, str) and x for x in route)
        ):
            raise ValueError(f"Invalid description, player count or route for {name}.")
    markers = [config.get("passMarker", "TEST_PASS:"), config.get("failMarker", "TEST_FAIL:")]
    if (
        not all(isinstance(m, str) and m.strip() for m in markers)
        or len({m.lower() for m in markers}) != 2
    ):
        raise ValueError("Pass and fail markers must be distinct non-empty strings.")
    return config


def parse_summary(lines):
    """Retain only the named attempts, verdicts and termination reasons."""
    runs = {}
    for line in lines:
        if match := RESULT.search(line):
            row = runs.setdefault(match["test"], {})
            code = match["result"].lower()
            status = {"passed": "PASS", "skipped": "INCOMPLETE", "notrun": "INCOMPLETE"}.get(
                code, "FAIL"
            )
            if row.get("status") != "FAIL":
                row["status"] = status
                row["detail"] = "" if code == "passed" else "Gauntlet reported " + match["result"]
        elif match := STOP.search(line):
            runs.setdefault(match["test"], {})["reason"] = brief(match[2])
        elif match := START.search(line):
            runs.setdefault(match["test"], {})
    return runs


def read_clients(root, test, since, config, notes):
    if not root:
        return []

    def stage(value):
        level = value.rsplit("/", 1)[-1].split("?")[0].split(".")[0]
        return config.get("maps", {}).get(level, level)

    good = config.get("passMarker", "TEST_PASS:")
    bad = config.get("failMarker", "TEST_FAIL:")
    marker = re.compile("|".join((ERROR_TAG, re.escape(bad), re.escape(good))), re.IGNORECASE)

    def passed(msg):
        return bool(EXIT_OK.match(msg) or msg.lower().startswith(good.lower()))

    clients = []
    for entry in sorted(root.iterdir()):
        if entry.name != test and not entry.name.startswith(test + "_("):
            continue
        for path in sorted(entry.rglob("ClientOutput.log")):
            try:
                if path.stat().st_mtime_ns < since * 1_000_000:
                    continue
                _, c = inspect_log(path, stage, marker, passed)
            except OSError as err:
                notes.append("Client log unavailable: " + brief(err))
                continue
            c["id"] = f"P{len(clients)}"
            finish_client(c)
            clients.append(c)
    return clients


def add_route(record, route):
    """Track the ordered prefix matched on each client, including repeated visits."""
    clients = record["clients"]
    progress = []
    for c in clients:
        index = 0
        for name in c["path"]:
            if index < len(route) and name == route[index]:
                index += 1
        if route:
            c.update(expected=route, missing=route[index:])
        if not c.get("fatal") and any(m["status"] == "PASS" for m in c["markers"]):
            c["result"] = "Verified" if index == len(route) else "Marker only"
        progress.append(index)
    for i, name in enumerate(route):
        seen = sum(value > i for value in progress)
        complete = bool(clients) and seen == len(clients)
        label = name
        if clients:
            unit = "client" if len(clients) == 1 else "clients"
            label = f"{name} · {seen}/{len(clients)} {unit}"
        record["steps"].append(
            {"name": label, "time": "", "status": "OBSERVED" if complete else "UNCONFIRMED"}
        )
    if route and (not clients or min(progress) < len(route)):
        record["notes"].append("The client logs do not confirm every expected map in order.")


def collect(
    lines, since, tests=(), code=None, iteration="", logs=None, config=None, checkpoints=None
):
    config = config or {}
    if logs and not logs.is_dir():
        raise ValueError(f"No log directory at {logs}")
    batch = dt.datetime.fromtimestamp(since / 1000, dt.UTC).isoformat()
    summary = parse_summary(lines)
    if not tests and not summary:
        raise ValueError("No attempts recognized. Supply --tests or check the Gauntlet summary.")
    for name in dict.fromkeys(tests or summary):
        if not re.fullmatch(NAME, name):
            raise ValueError(f"Unexpected Gauntlet test name {name!r}")
        item = summary.get(name, {})
        spec = config.get("tests", {}).get(name, {})
        r = blank(name, f"{name}-{since}", batch)
        r.update(
            batch=batch,
            iteration=iteration,
            exit=code,
            description=spec.get("description", ""),
            runner=item.get("status", ""),
            status=item.get("status", "INCOMPLETE"),
        )
        clients = read_clients(logs, name, since, config, r["notes"])
        # The runner can clean up a test's artifact folder before the batch exits.
        if checkpoints is not None:
            earlier = checkpoints.get(name, [])
            if len(earlier) > len(clients):
                clients = list(earlier)
                r["notes"].append("Using client logs captured at the first verdict.")
            elif clients:
                checkpoints[name] = list(clients)
        count = max(spec.get("players", 0), len(clients))
        for i in range(len(clients), count):
            c = client(f"P{i}")
            finish_client(c)
            clients.append(c)
        r.update(clients=clients, count=count)
        add_route(r, spec.get("route", []))
        failure = next((c["id"] + " · " + c["fatal"] for c in clients if c.get("fatal")), None)
        if failure or item.get("reason"):
            if item.get("detail") and item["detail"] != "Gauntlet reported Failed":
                r["notes"].append(item["detail"] + ".")
            if r["runner"] == "PASS":
                r["notes"].append("Explicit failure evidence overrides the runner pass.")
            r.update(status="FAIL", reason=failure or item["reason"])
        elif r["status"] != "PASS":
            r["reason"] = item.get("detail") or "No final test verdict was recorded."
        if code not in (None, 0):
            r["notes"].append(f"Exit {code} applies to the entire batch.")
        yield r
