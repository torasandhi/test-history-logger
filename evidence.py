"""Shared log reader and report data structures."""

import re

WORLD = re.compile(
    r"Bringing World (.+?) up for play|Took [\d.]+ seconds to LoadMap\((.+?)\)|LoadMap Complete\s+(.+?)(?:\s|$)",
    re.IGNORECASE,
)
ISSUE = re.compile(
    r": Error:|: Warning:.*(?:TravelFailure|timed out|NetworkFailure|failed to (?:join|create|travel|load map))|Broadcast(?:Network|Travel)Failure",
    re.IGNORECASE,
)


def brief(value):
    t = " ".join(str("" if value is None else value).split())
    t = re.sub(r"(?i)\bauthorization[\s:=]+(?:basic|bearer)\s+\S+", "[redacted]", t)
    t = re.sub(
        r"(?i)\b(?:bearer|authorization|password|token|api[-_]?key)[\s=:]+\S+", "[redacted]", t
    )
    t = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?", "[address]", t)
    t = re.sub(r"[\w.-]*[a-fA-F0-9]{32}\b", "[id]", t)
    return t[:310]


def client(pid):
    return {
        "id": pid,
        "role": "",
        "route": [],
        "samples": [],
        "markers": [],
        "issues": [],
        "result": "Missing",
        "log": "",
    }


ERROR_TAG = r"TEST COMPLETE\. EXIT CODE:|LogLoad: Error: Failed to enter\b|Fatal error[:!]|Assertion failed:|Unhandled Exception:|Fatal world leaks detected|: Fatal:"
EXIT_OK = re.compile(r"TEST COMPLETE\. EXIT CODE:\s*0\b", re.IGNORECASE)


def inspect_log(path, stage, tag, is_pass, metadata=None, metadata_key=None):
    """Extract bounded diagnostics and transitions without keeping a command line."""
    c = client("")
    c["log"] = str(path)
    run_id = ""
    seen = {}
    with path.open(encoding="utf-8-sig", errors="replace") as f:
        for num, line in enumerate(f, 1):
            if "Command Line:" in line or (metadata_key and metadata_key in line):
                if metadata:
                    run_id = metadata(line, c) or run_id
                continue
            if "Process exited before log file created" in line:
                c["issues"].append(
                    {
                        "text": "Process exited before log file created",
                        "line": num,
                        "time": "",
                        "stage": "Startup",
                        "count": 1,
                    }
                )
                continue
            world = WORLD.search(line)
            marker = tag.search(line)
            if not world and not marker and not ISSUE.search(line):
                continue
            clock = re.search(r"\[\d+\.\d+\.\d+-(\d\d\.\d\d\.\d\d):(\d+)\]", line)
            when = clock[1].replace(".", ":") + "." + clock[2] if clock else ""
            if world:
                level = next(x for x in world.groups() if x)
                name = stage(level)
                if (
                    not c["route"]
                    or c["route"][-1]["name"] != name
                    or c["route"][-1]["map"] != level.split("/")[-1].split(".")[0]
                ):
                    c["route"].append(
                        {
                            "name": name,
                            "map": level.split("/")[-1].split(".")[0],
                            "line": num,
                            "time": when,
                        }
                    )
                continue
            phase = c["route"][-1]["name"] if c["route"] else "Startup"
            if marker:
                msg = brief(line[marker.start() :])
                ok = is_pass(msg)
                if len(c["markers"]) < 30:
                    c["markers"].append(
                        {
                            "text": msg,
                            "line": num,
                            "time": when,
                            "stage": phase,
                            "status": "PASS" if ok else "FAIL",
                        }
                    )
                if not ok:
                    c.setdefault("fatal", msg)
            else:
                msg = brief(re.sub(r"^(?:\[[^]]*\])+", "", line))
                key = (phase, msg)
                if key in seen:
                    seen[key]["count"] += 1
                elif len(seen) < 32:
                    info = {"text": msg, "line": num, "time": when, "stage": phase, "count": 1}
                    c["issues"].append(info)
                    seen[key] = info
                else:
                    c["omitted"] = c.get("omitted", 0) + 1
    return run_id, c


def finish_client(c, verified=lambda marker: True):
    # A final marker only validates the stage that produced it. Do not backfill skipped maps.
    for i, visit in enumerate(c["route"]):
        end = c["route"][i + 1]["line"] if i + 1 < len(c["route"]) else float("inf")
        events = [m for m in c["markers"] if visit["line"] <= m["line"] < end]
        visit["status"] = "Observed"
        if any(m["status"] == "FAIL" for m in events):
            visit["status"] = "Failed"
        elif any(m["status"] == "PASS" and verified(m["text"]) for m in events):
            visit["status"] = "Verified"
    c["path"] = [x["name"] for x in c["route"]]
    if not c["path"] or len(set(c["path"])) < len({x["name"] for x in c["samples"]}):
        c["path"] = []
        for x in c["samples"]:
            if not c["path"] or x["name"] != c["path"][-1]:
                c["path"].append(x["name"])
    if c.get("fatal"):
        c["result"] = "Failed"
    elif c.get("expectedCrash"):
        c["result"] = "Injected exit"
    elif c["path"] or c["markers"]:
        c["result"] = "Observed"


def blank(test, key, utc):
    return {
        "test": test,
        "id": key,
        "utc": utc,
        "status": "INCOMPLETE",
        "reason": "",
        "steps": [],
        "clients": [],
        "checks": [],
        "notes": [],
        "requirements": [],
        "runner": "",
        "scenario": "",
        "folder": "",
        "metrics": {},
        "http": {},
        "iteration": "",
        "exit": None,
    }
