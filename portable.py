"""Small import contract for other test runners."""

import datetime as dt
import json

from evidence import blank, brief


def string(item, key, default=None):
    value = item.get(key, default)
    if not isinstance(value, str) or (default is None and not value.strip()):
        raise ValueError(f"Expected a string for {key}.")
    return value


def status(item, step=False):
    value = string(item, "status")
    allowed = {"PASS", "FAIL", "INCOMPLETE"}
    if step:
        allowed.update(("OBSERVED", "UNCONFIRMED"))
    if value not in allowed:
        raise ValueError(f"Unknown status {value!r}.")
    return value


def load_runs(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, list) or not data:
        raise ValueError("Expected a non-empty array of attempts.")
    ids = set()
    for index, item in enumerate(data, 1):
        if not isinstance(item, dict) or set(item) - {
            "id",
            "test",
            "utc",
            "status",
            "steps",
            "description",
            "reason",
            "batch",
            "iteration",
        }:
            raise ValueError(
                f"Invalid attempt or unknown field in row {index}. See docs/formats.md."
            )
        key = string(item, "id")
        if key in ids:
            raise ValueError(f"Duplicate attempt ID {key!r}.")
        ids.add(key)
        start = dt.datetime.fromisoformat(string(item, "utc"))
        if start.utcoffset() is None:
            raise ValueError("Include a UTC offset or Z on each timestamp.")
        r = blank(string(item, "test"), "json:" + key, start.astimezone(dt.UTC).isoformat())
        verdict = status(item)
        r.update(
            status=verdict,
            runner=verdict,
            reason=brief(string(item, "reason", "")),
            description=string(item, "description", ""),
            iteration=string(item, "iteration", ""),
            batch=string(item, "batch", ""),
        )
        if not isinstance(item.get("steps", []), list):
            raise TypeError("steps must be a list.")
        for s in item.get("steps", []):
            if not isinstance(s, dict) or set(s) - {"name", "status", "time"}:
                raise ValueError("Each step accepts name, status and an optional time.")
            step = {
                "name": string(s, "name"),
                "status": status(s, True),
                "time": string(s, "time", ""),
            }
            r["steps"].append(step)
            if step["status"] == "FAIL":
                r["status"] = "FAIL"
                r["reason"] = r["reason"] or step["name"]
        yield r
