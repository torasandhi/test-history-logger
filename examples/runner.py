"""Synthetic console and client output. Run in an empty scratch directory."""

import sys
from pathlib import Path


def log(test, number, events):
    path = (
        Path("Logs")
        / (test + "_(Win64_Development_Client)")
        / f"Client_{number}"
        / "ClientOutput.log"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for i, event in enumerate(events):
        if event.startswith("M_"):
            event = f"LogWorld: Bringing World /Game/Maps/{event} up for play"
        lines.append(f"[2026.01.01-09.30.{i:02d}:000] {event}")
    path.write_text("\n".join(lines), encoding="utf-8")


print("Starting Test Arena.Join")
for player in range(2):
    log("Arena.Join", player, ["M_Title", "M_Hub", "M_Arena", "ARENA_OK: roster has two players"])
print("Arena.Join (Win64 Development Client) result=Passed")
print("Starting Test Arena.Rejoin")
log(
    "Arena.Rejoin",
    0,
    ["M_Hub", "LogNet: Warning: NetworkFailure", "ARENA_FAIL: no join response after 30 seconds"],
)
print("Arena.Rejoin Result: TimedOut")
print("Starting Test Arena.NextRound")
# The interrupted attempt never produced a verdict.
sys.exit(1)
