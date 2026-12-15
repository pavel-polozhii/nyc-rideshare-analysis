# README analysis - contract

Medians for the README "Findings" section, straight from the raw trip files. The dashboard shows averages
and the share of long waits; medians live only here (project decision 2026-11-10). The result is a
snapshot on a date: the README says "Analysis of <period_start> – <period_end>, run on <run_date>".

## Command

`python -m src.analysis [--raw-dir DIR] [--out DIR]` - defaults `download.raw_dir` (the settings have no `paths:` section) and `analysis.out_dir`
from `config/settings.yaml`. Implementation: `src/analysis.py` runs `sql/trips.sql` (the reasons) and `sql/medians.sql` one raw file at
a time, so memory holds one month. Writes two CSV files into `--out` (created if missing), overwriting them.

## Which trips count

Exactly the trips that count in the dashboard measures (`docs/prepare.md`): a trip counts for **wait**
when it has no wait exclusion reason, for **time to pickup** when it has no pickup exclusion reason -
the same reasons, in the same order, with the same `metrics.wait_from` per company, `metrics.max_time_s`
and the same zone -> area lookup. Wait = `on_scene_datetime - request_datetime`, time to pickup =
`pickup_datetime - request_datetime`, in seconds. Month = the file's month (`fhvhv_tripdata_YYYY-MM`).
Every trip file in the raw folder is used; a company with no counted trips in a cell gives no row.

## Slices (all from `analysis:` in `config/settings.yaml`, nothing in code)

- `all` - slice `All`.
- `area` - slice = the area name of the pickup zone (the same area names as the dashboard).
- `time_band` - slices from `analysis.time_bands`: each has a `label`, a `day_type` (`weekday` /
  `weekend`, by `calendar.weekend_dows`) and `hours` [first, last], inclusive, by the request hour.
  A trip outside every band is in no `time_band` row.

## `medians.csv`

Columns, in this order: `measure` (`wait` / `pickup`), `company`, `month` (`YYYY-MM`), `slice_kind`
(`all` / `area` / `time_band`), `slice`, `n` (counted trips, integer), `median_s` (exact median of the
seconds, `quantile_cont` 0.5, rounded half away from zero to whole seconds, integer).
Rows sorted by measure, company, month, slice_kind, slice.

## `meta.csv`

Columns `key`, `value`: `run_date` (UTC date of the run, `YYYY-MM-DD`), `period_start`, `period_end`
(first and last month of the last-12-months window, as on the dashboard), `months` (count of files read).

## Errors

No trip file in the raw folder, or no zone lookup → exit code 1 with a message naming the folder.
