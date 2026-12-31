# Carnifall profile

Use this profile for the original menu controllers and failover scenarios. The default Gauntlet reader works independently of these files. For a new game, start with [project settings](../docs/gauntlet.md#project-settings).

## Import existing recovery evidence

Run from the logger root. Provide your actual paths. The script reads the project and engine folders and writes to the separate output directory.

```powershell
$project = 'D:\Games\Carnifall'
$engine = 'D:\UnrealEngine\UE_5.6'
$out = 'archives/carnifall'

python history.py --profile carnifall --project $project --engine $engine --import-existing --out $out
python manage.py --out $out
```

The importer looks in `Saved/GauntletRecovery/<scenario>-YYYYMMDD-HHMMSS-<8 hex digits>/`. It reads case results, parameters, requirements, step timing, player snapshots, state comparisons and selected HTTP events when present. Recovery logs must contain the matching attempt ID and player identifier. The importer cannot reconstruct old menu tests from reused client logs alone.

## Connect an existing launcher

If your launcher already invokes `history.py`, point the reporter at this copy and add `--profile carnifall` and a dedicated `--out` to both checkpoint and final calls. Keep the existing test selection and exit-code handling. For example, after a batch in a PowerShell launcher that already has these variables:

```powershell
$summary | python -B $reporter --profile carnifall --project $projectRoot --engine $engine `
    --since $started --tests ($reportedTests -join ',') --iteration "$iteration/$Repeat" `
    --code $runExit --out $out
```

For an individual verdict use `--tests $name --checkpoint` in place of the test list and `--code`. Keep `$started` in Unix milliseconds identical for the whole batch. Use absolute output paths if the launcher changes directories. The generic `capture.py` wrapper reads ordinary Gauntlet results only.

## Interpreting scenarios

- Menu tests use role-specific expected routes. P0 represents the host when role information is present. Recovery tests use the controller's player ID because the host can change.
- Explicitly injected exits are distinguished from unexpected exits. A successful runner verdict can still have a failed restoration check. Look at the expected and actual values under **State checks**.
- If logs are missing, compare the staged build and controller configuration. A missing sample alone cannot tell you why a process stopped.
- [descriptions.json](descriptions.json) contains the short test explanations. [carnifall.py](carnifall.py) contains the project-specific parsing and verification rules. No game source, database or private run artifacts are required to run the synthetic test suite.
