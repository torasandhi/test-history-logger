"""Stream a Gauntlet command to the terminal and checkpoint its named results."""

import argparse
import subprocess
import sys
import time
from pathlib import Path

import gauntlet
from history import HERE, save


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "Reports")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--logs", type=Path)
    parser.add_argument("--iteration", default="")
    parser.add_argument(
        "command", nargs=argparse.REMAINDER, help="-- followed by the runner and its arguments"
    )
    args = parser.parse_args()
    cmd = args.command
    if cmd[:1] == ["--"]:
        cmd = cmd[1:]
    if not cmd:
        parser.error("Supply -- followed by a runner command.")
    try:
        config = gauntlet.load_config(args.config)
    except (TypeError, ValueError, OSError) as error:
        parser.error(str(error))
    started = time.time_ns() // 1_000_000
    lines = []
    completed = set()
    checkpoints = {}

    def report(tests, code):
        try:
            artifacts = args.logs
            if artifacts and not artifacts.is_dir():
                print(
                    f"No logs found under {artifacts}. Using available checkpoint evidence.",
                    file=sys.stderr,
                )
                artifacts = None
            records = list(
                gauntlet.collect(
                    lines, started, tests, code, args.iteration, artifacts, config, checkpoints
                )
            )
            save(args.out, records)
            print(f"Saved {len(records)} attempt(s) to {args.out}", flush=True)
        except Exception as error:  # noqa: BLE001 - keep the runner alive if reporting breaks
            # Reporting must not interrupt the runner or replace its exit code.
            print(f"History update failed: {error}", file=sys.stderr)

    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace"
    ) as proc:
        for line in proc.stdout:
            print(line, end="", flush=True)
            verdict = gauntlet.RESULT.search(line)
            if verdict or gauntlet.START.search(line) or gauntlet.STOP.search(line):
                lines.append(line)
            if verdict and verdict["test"] not in completed:
                completed.add(verdict["test"])
                report([verdict["test"]], None)
        code = proc.wait()
    if lines:
        report([], code)
    else:
        print("No Gauntlet attempts recognized. No history added.", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
