# Data guide

## Other runners

A build script, API test or non-Unreal game can write a UTF-8 JSON array. Send one object per attempt. See [the complete example](../examples/results.json).

```json
[
  {
    "id": "pipeline-381-login-1",
    "test": "Login",
    "utc": "2026-01-02T09:30:00Z",
    "status": "FAIL",
    "batch": "pipeline-381",
    "description": "Can a returning player sign in?",
    "reason": "The profile request timed out.",
    "steps": [
      {"name": "Authenticate", "status": "PASS", "time": "+0.2s"},
      {"name": "Load profile", "status": "FAIL", "time": "+5.2s"}
    ]
  }
]
```

```sh
python history.py --import-json results.json --out archives/login
python manage.py --out archives/login
```

| Field | Contract |
| --- | --- |
| `id` | Required, unique nonempty string per attempt. Reuse it for corrections. Choose a new one for each retry. |
| `test` | Required, stable nonempty test name. |
| `utc` | Required ISO 8601 timestamp with Z or a UTC offset. |
| `status` | Required. Use `PASS`, `FAIL` or `INCOMPLETE`. |
| `description`, `reason` | Optional strings for the purpose and outcome. |
| `batch`, `iteration` | Optional strings for selecting related runs and displaying the repeat number. |
| `steps` | Optional ordered array. Each entry requires a name and a status, and may have a time string. Steps also accept `OBSERVED` and `UNCONFIRMED`. A failed step overrides a passing run. |

The importer validates the full file before writing. Unknown fields, duplicate IDs and invalid timestamps reject the import. Internally, these IDs receive a `json:` prefix. The archive's `History.json` contains additional report fields and cannot be used directly as this input. Copy the SQLite file to move the entire archive.

## Storage and privacy

| File in the output directory | Purpose |
| --- | --- |
| `History.sqlite` | Primary database. Includes attempts, groups and deleted IDs. |
| `Open Report.html` | Self-contained read-only dashboard. Keep the two export files beside it for download links. |
| `History.json` | All extracted evidence, including local dates and group assignments. |
| `Summary.csv` | One row per attempt, suitable for spreadsheet analysis. |

Exports include the **whole archive** even when the dashboard is filtered. The logger skips Unreal command lines and masks some values in diagnostic excerpts. Paths, IDs, custom messages and other sensitive details can still appear. Review before sharing. Store real outputs under `archives/` or outside the repository. Use `*.local.json` for private settings.

The database exposes `grouped_runs`, `clients`, `steps` and `checks` views. For example, count failures by test and iteration group in a SQLite client.

```sql
SELECT group_name, test, COUNT(*) AS attempts,
       SUM(status = 'FAIL') AS failures,
       SUM(status = 'INCOMPLETE') AS incomplete
FROM grouped_runs
GROUP BY group_name, test
ORDER BY failures DESC, test;
```

A group can span dates and batches. Each attempt belongs to at most one group. Select all entries in a group and move them to a new name to rename it. If another browser changes the selection, refresh and reselect before retrying.
