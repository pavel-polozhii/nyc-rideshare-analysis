# Refresh (the weekly scheduled run)

## Purpose

Once a week on GitHub (and by a button) checks whether TLC has published the next month; if so,
downloads only that month, prepares it, checks it on itself, rebuilds the sheet tables and writes them
to the Google Sheet. Nothing new → nothing changes. Data too old → the run is red (GitHub emails the
maintainer). Any failed check → nothing is written, the run is red.

## Location

- `src/refresh.py` - `run(cfg, today, target, *, month=None, write_enabled, deps=None) -> Result`;
  CLI `python -m src.refresh [--month YYYY-MM] [--target test|live]`.
- `.github/workflows/refresh.yml` - the schedule and the button. It lives in the working repository only: this
  public copy is a snapshot and does not run the refresh.

## API

| Name | What it does |
|---|---|
| `RefreshError` | Every red outcome below; the CLI prints it and exits 1. |
| `Result` | dataclass: `state` (`"nothing_new"`, `"dry_run"`, `"written"`), `month` (the new month or `None`), `message`. |
| `stored_months(cfg, monthly_dir=None) -> list[str]` | Months present in `prepare.monthly_dir`, sorted. |
| `stale(newest, today, cfg) -> str or None` | `None` when `today − last day of newest ≤ freshness.max_age_days`; otherwise a one-line reason naming the newest month (`YYYY-MM`), its age in days and today. |
| `check_new_month(month, monthly_dir, raw_file, cfg) -> list[str]` | Problems of a freshly prepared month (empty = fine): per company, trips in `by_area` = rows of its code in the raw file; the month's log invariants (`in = Σ kept + Σ dropped`; per measure `kept = n + Σ excluded`); month totals inside `new_month_checks` (driver share = Σ pay / Σ fare, tip share = Σ tips / Σ fare, fare per mile = Σ fare / Σ miles, average wait in minutes = Σ wait s / wait_n / 60 - skipped when wait_n is 0); row counts of `by_area` and `by_zone` ≤ `new_month_checks.max_rows` . |
| `run(...)` | The steps below. `deps` lets tests replace the outside world: `probe`, `fetch`, `prepare_month`, `build`, `write_tables`, `read_tables`, `write`, `open_book` (defaults: the real functions of `src.download`, `src.prepare`, `src.build`, `src.write`). |

## Steps of `run`

1. `months = stored_months()`; none stored → `RefreshError`.
2. Target month: `month` if given (manual "pretend this is new" run - it must be a published month), else
   the month after the newest stored one.
3. `probe` the target month's file (with the downloader's retry rule):
   - `not_published` and no `month` given → **freshness**: `stale(newest, today)`; stale →
     `RefreshError` (red, the message names the dates); fresh → `Result("nothing_new")`. Nothing else
     happens: no download, no write, no file changed.
   - `not_published` with `month` given → `RefreshError`.
   - `blocked` / `error` after retries → `RefreshError` (never "nothing new").
   - `published` → go on.
4. `fetch` the trip file and the two zone files into `download.raw_dir`.
5. `prepare_month` into a **temporary** monthly folder first; `check_new_month` on it; any problem →
   `RefreshError` listing them, `data/monthly/` untouched. Clean → move the month into
   `prepare.monthly_dir` (replacing a pretend month of the same name).
6. `build` from `prepare.monthly_dir` with `run_id` = `<UTC time>-<month>` and `now` = UTC now;
   `write_tables` into `prepare.sheets_dir`.
7. `write_enabled` false → `Result("dry_run")`: tables built, nothing written to Google.
   True → `read_tables`, `open_book(target)`, `write`; → `Result("written")`. A `WriteError` →
   `RefreshError`.

`today` is a `date` passed in (the CLI uses UTC today), so the freshness rule is testable. The CLI
sets `write_enabled` from the environment: true only when the key file exists (`GOOGLE_KEY_FILE`).

## The workflow (`.github/workflows/refresh.yml`, working repository only)

- Triggers: `schedule` once a week (cron in the file, a weekday early morning UTC) and
  `workflow_dispatch` with inputs `month` (optional) and `target` (`test` default, or `live`); the
  schedule always uses `live`.
- `concurrency: { group: refresh, cancel-in-progress: false }` - a second run waits.
- `permissions: contents: write` (to commit the month); nothing else.
- Steps: checkout → setup Python 3.13 with pip cache → `pip install -r requirements.txt` → write the
  key from secret `GOOGLE_SHEETS_KEY` to `$RUNNER_TEMP/key.json` **only if the secret is set** and
  export `GOOGLE_KEY_FILE` → `python -m src.refresh` with `--target` and `--month` from inputs, env
  `SHEET_ID_TEST`/`SHEET_ID_LIVE` from repository variables → if `data/monthly/` changed and the result
  was `written` with target `live` and no `month` input (a pretend run never commits), commit only
  `data/monthly/` as `github-actions[bot]`
  (`41898283+github-actions[bot]@users.noreply.github.com`) with message
  `Data: add YYYY-MM (scheduled refresh)` and push; a push rejected because main moved → fetch,
  rebase, push once more.
- Without the secret every run is a dry run: it checks and builds but writes and commits nothing.
  To stop live writes, remove the variable `SHEET_ID_LIVE` or the secret.

## Details the code fixed

- The CLI's last stdout line is `refresh-result state=<state> month=<YYYY-MM or empty>`; the workflow
  turns it into step outputs `state` and `month`. A red run prints `refresh: <reason>` to stderr, exit 1.
- `--target` defaults to `test`. `write_enabled` in the CLI = the key file exists, found like
  `open_book` does (env `GOOGLE_KEY_FILE`, else `sheets.key_file`).
- `deps` also takes `sleep` (default `time.sleep`): the downloader's `pause_between_files_s` is kept
  between the three files (the tests set it to 0).
- Warnings returned by `write` are printed to stderr as `refresh: warning: ...` and never fail the run.
- `check_new_month`: the totals are of the whole month (both companies together); the log invariant
  `kept = n + Σ excluded` is checked per company; a zero denominator (no fare, no miles) is a problem;
  `by_zone` is compared with `max_rows.by_zone` (no separate window limit exists in settings).
- The temporary monthly folder is made next to `prepare.monthly_dir` (same disk, so the move is one
  rename) and removed afterwards, also on failure.
- A `--month` that is not `YYYY-MM` is a `RefreshError`; any `DownloadError`, `PrepareError` or
  `WriteError` becomes a `RefreshError`.
- Workflow: schedule is Wednesday 05:17 UTC; the push goes to the branch the run started on.

## Settings

`freshness.max_age_days`, `new_month_checks.*`, plus everything the called modules use.

## Links

Uses `src.download`, `src.prepare`, `src.build`, `src.write`.
