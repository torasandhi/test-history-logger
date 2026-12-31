# Test History Logger

Keep a searchable history of Unreal Gauntlet runs on your machine. Open a failure to see the maps each player reached, what the controller verified, and the log lines that explain where the test stopped. Group attempts by build or iteration to compare results across days.

Other test runners can send [a small JSON file](docs/formats.md#other-runners). The logger uses Python's standard library, SQLite and a browser. No package install, database server or Unreal plugin is required.

![Sample reconnect failure with a client stuck in the lobby and an unconfirmed arena visit](docs/dashboard.png)

## Try it in a minute

Use Python 3.11 or newer with SQLite 3.38 or newer. If your system calls Python `python3`, use that command instead.

```sh
git clone https://github.com/torasandhi/test-history-logger.git
cd test-history-logger
python examples/demo.py
python manage.py --out archives/demo/Reports
```

The browser opens with three synthetic attempts. **Arena.Join** passes, **Arena.Rejoin** times out in the lobby, and **Arena.NextRound** starts without a verdict. Expand the failed client to see where it stopped. Select the batch and use **Group runs** to label it. Running the demo again adds a new batch.

Keep the terminal open while editing. Press Ctrl+C when finished. The demo runs without Unreal and stores everything in `archives/demo/`.

## Connect your project

| What you have | Where to start |
| --- | --- |
| A working Gauntlet command | [Wrap the command with capture.py](docs/gauntlet.md#live-capture) |
| A Gauntlet transcript | [Import saved output](docs/gauntlet.md#saved-output) |
| Custom levels and controller assertions | [Configure maps and markers](docs/gauntlet.md#project-settings) |
| A runner outside Unreal | [Export attempts as JSON](docs/formats.md#other-runners) |
| Carnifall recovery bundles | [Use the optional profile](profiles/README.md) |

Give each project its own `--out` directory. Use the **same directory** for recording, viewing and rebuilding. The default is `Reports/` beside the scripts. On Windows, double-click **Open Test History.cmd** for that default archive.

```sh
python history.py --import-json examples/results.json --out archives/shop
python manage.py --out archives/shop
```

## Read the archive

- **PASS** means the runner or scenario reported success. Explicit failure evidence can override a pass. **FAIL** includes timeouts. **INCOMPLETE** means the logger has no final verdict or the runner skipped the test.
- A loaded map is **Observed**. A controller marker can verify a check on that map. Success on a later map does not prove a missing intermediate visit.
- Each row represents an attempt. Combine date, group, test and status filters. Search covers descriptions, steps and diagnostics.
- Collection works while the browser is closed. Refresh an open page after a save. The editor binds to `127.0.0.1` on an available port. Use `--no-browser` to print the address without opening a tab.
- **Delete selected** permanently removes the chosen attempts after confirmation. The archive remembers deleted IDs to keep them out on re-import. Original runner files stay on disk.

Back up `History.sqlite` while idle. Run `python history.py --out archives/shop` to rebuild HTML, CSV and JSON from that database. See [storage and privacy](docs/formats.md#storage-and-privacy) before sharing exports.

## Development

Run `python -B -m unittest -v` from the repository root. Tests use temporary files, synthetic logs and a loopback HTTP server. They require no game build.

`capture.py` runs a command. `gauntlet.py` and `evidence.py` interpret its output. `portable.py` validates custom imports. `history.py` owns storage and exports. `manage.py` serves the local editor, and `dashboard.html` is its offline template. Project-specific recovery rules live in `profiles/`.
