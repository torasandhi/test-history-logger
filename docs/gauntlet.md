# Gauntlet integration

## Live capture

Start with a working command that runs one batch. Put logger options before `--` and your command after it. Launch from the same working directory you normally use. Adjust the paths and test name in this PowerShell example.

```powershell
$logger = 'C:\Tools\test-history-logger'
$engine = 'D:\UnrealEngine\UE_5.6'
$project = 'D:\Games\Arena\Arena.uproject'
$out = "$logger\archives\arena"

python "$logger\capture.py" --out $out --logs "$engine\GauntletTemp\Logs" --config "$logger\examples\project.json" -- `
    "$engine\Engine\Build\BatchFiles\RunUAT.bat" RunUnreal "-project=$project" "-test=Arena.Join" -platform=Win64 -configuration=Development
$runnerExit = $LASTEXITCODE
```

Keep the arguments your project needs, such as build selection and custom AutomationTool scripts. The wrapper streams the console, saves each first verdict, then updates the same attempts with the final exit code and diagnostics. A report write failure does not replace the runner's exit code. Open the archive with `python manage.py --out archives/arena` from the logger folder.

**Use one invocation per repeat.** Within a batch a fully qualified name identifies one attempt. Gauntlet sometimes prints the same verdict twice. The logger merges duplicate summaries. To retry a test, invoke the wrapper again and optionally pass `--iteration 2/3` before `--`. A forced stop preserves completed checkpoints. The current attempt may be absent if the wrapper itself is killed.

## Saved output

Use a UTF-8 transcript and the original start time in Unix milliseconds. A summary is enough for verdicts. Add `--logs` for client evidence.

```sh
python history.py --input console.txt --since 1767259800000 --code 1 --out archives/arena
```

The parser recognizes these lines, including when prefixed with log timestamps.

```text
Starting Test Arena.Join
Arena.Join (Win64 Development Client) result=Passed
Starting Test Arena.Rejoin
Terminating Test Arena.Rejoin due to maximum duration of 30 seconds
Arena.Rejoin Result: TimedOut
Starting Test Arena.NextRound
```

Here the first test passes, the second fails and the third is incomplete. A nonzero batch exit alone does not fail every test. Supply `--tests Arena.Join,Arena.Rejoin` to restrict the import or identify attempts missing from the transcript. Include only names that actually ran. Without `--input`, batch mode reads standard input.

For an existing launcher, record the start **before** launching with `[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()`. Pipe the summary to `history.py --since <start> --tests <one-name> --checkpoint` after a verdict. At the end, pipe the complete summary with the same start, all attempted names and `--code <exit>`. Save the native exit code before calling Python.

## Project settings

Copy [examples/project.json](../examples/project.json) to `arena.local.json` and pass `--config arena.local.json`. All settings are optional.

| Field | Meaning |
| --- | --- |
| `maps` | Map each level's short asset name to a label. Unlisted levels keep their names. |
| `passMarker`, `failMarker` | Literal strings to find in client logs. Defaults are `TEST_PASS:` and `TEST_FAIL:`. |
| `tests` | Keyed by fully qualified runner name, including namespace. |
| `description` | Short purpose displayed on the run card and detail panel. |
| `players` | Expected participant count. Missing clients appear as missing evidence. |
| `route` | Ordered display labels expected on every client. Extra maps are allowed. Repeated labels require repeated visits. |

Point `--logs` at the directory **containing** the per-test folders, or use `history.py --engine <UE installation>` for `GauntletTemp/Logs`. The generic reader searches these layouts recursively.

```text
Logs/
  Arena.Join_(Win64_Development_Client)/
    Client_0/ClientOutput.log
    Client_1/ClientOutput.log
  Arena.Rejoin/
    ClientOutput.log
```

Only files modified since the batch started are considered. P0, P1 and subsequent IDs follow sorted log paths. They do not imply host authority. Keep concurrent runs in separate log roots. If Gauntlet has already reused an old folder, point to a saved copy of the matching logs or omit `--logs`.

## Troubleshooting

- **No attempts recognized** — compare your output with the example. For different runner formats, use [JSON import](formats.md#other-runners).
- **Verdict without players** — check the folder name, timestamps and log filenames. A missing log does not establish that a player failed.
- **Unconfirmed route** — check the display labels and actual map loads. Issuing a travel request alone does not count.
- **Export locked** — close the CSV in spreadsheet software. Rebuild with `python history.py --out <directory>` before retrying an edit.
