"""Run the example from any directory. Keep demo data separate from real history."""

import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
root = here.parent
work = root / "archives" / "demo"
work.mkdir(parents=True, exist_ok=True)
code = subprocess.call(
    [
        sys.executable,
        root / "capture.py",
        "--config",
        here / "project.json",
        "--logs",
        "Logs",
        "--out",
        "Reports",
        "--",
        sys.executable,
        "-u",
        here / "runner.py",
    ],
    cwd=work,
)
if code != 1 or not (work / "Reports" / "History.json").is_file():
    raise SystemExit("Demo failed to generate the report.")
print(
    "The simulated timeout is intentional. Open the demo with python manage.py --out archives/demo/Reports"
)
