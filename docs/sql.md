# SQL files

Files: `sql/zone_area.sql`, `sql/raw_counts.sql`, `sql/trips.sql`, `sql/metrics.sql`, `sql/by_area.sql`,
`sql/by_zone.sql`, `sql/cleaning_log.sql`, `sql/zones.sql`, `sql/price_match.sql`, `sql/wait_by_price.sql`, `sql/build_by_area.sql`, `sql/build_by_zone.sql`,
`sql/build_trend.sql`, `sql/build_price_match.sql`, `sql/build_wait_by_price.sql`, `sql/build_cleaning_log.sql`, `sql/medians.sql`.

## Purpose

Every query of the project, one per file, run by DuckDB from `src/prepare.py` and `src/build.py`. The
definitions they implement are in `docs/prepare.md`; this page says which file does what and what each
one needs before it runs.

## Location

`sql/`. Run through `prepare.run_sql` / `prepare.fetch_frame`; constants arrive as bound parameters
(`$name`) or small temp tables built from `config/settings.yaml` - never as literals.

## Files

| File | Runs in | Needs | Produces |
|---|---|---|---|
| `zone_area.sql` | prepare, build | temp tables `airports`, `unknown_ids`, `borough_area`, `area_names` | temp table `zone_area` (zone → area; NULL = maps to nothing → `PrepareError`) |
| `raw_counts.sql` | prepare | `$raw_file` | temp table `raw_counts` (rows per license code, dropped codes too) |
| `trips.sql` | prepare | `params`, `companies`, `weekend`, `unknown_ids`, `zone_area`, `$raw_file` | temp table `trips`: one row per trip, the exclusion reason of each measure, the four flags, and for prices `do_zone`, `shared`, `dist_bin`, `same_eligible` (money_ok and not shared) |
| `metrics.sql` | prepare | `trips`, `params` | temp table `trip_metrics`: per-trip contributions to the 13 metrics, in contract order - the only place the metrics are written |
| `by_area.sql` | prepare | `trip_metrics` | monthly `by_area` |
| `by_zone.sql` | prepare | `trip_metrics` | monthly `by_zone` |
| `price_match.sql` | prepare | `trips`, `params`, `price_pair`, `dist_bands`, `hour_bands` | monthly `price_match` with generic names `a_*` / `b_*` (`prepare` renames them from `prices.pair`) |
| `wait_by_price.sql` | prepare | `trips`, `params`, `price_pair`, `$band_order` | monthly `wait_by_price`: every group with a trip, waits split by price band |
| `cleaning_log.sql` | prepare | `raw_counts`, `trips`, `companies`, `params` | monthly cleaning log, zero rows included |
| `medians.sql` | analysis | `trips`, `time_bands` | rows `measure, company, month, slice_kind, slice, n, median_s` of one file month: exact medians over trips with no reason for the measure (`docs/analysis.md`) |
| `zones.sql` | build | `zone_area`, `$shapes`, `$source_crs`, `$target_crs` | sheet table `zones` with centroids |
| `build_by_area.sql` | build | `$files` (window + year-ago months), `$year_ago` | sheet `by_area` with `period` |
| `build_by_zone.sql` | build | `$files` (window months) | sheet `by_zone`, summed over the window |
| `build_trend.sql` | build | `$files` (trend months) | sheet `trend`, per year |
| `build_price_match.sql` | build | `$files`, `$year_ago` | sheet `price_match` with `period` |
| `build_wait_by_price.sql` | build | `$files`, `$year_ago`, `$band_order` | sheet `wait_by_price` with `period` |
| `build_cleaning_log.sql` | build | `$files` (window and trend months) | sheet `cleaning_log` |

## Examples

```bash
.venv/bin/python -m src.prepare && .venv/bin/python -m src.build
```

## Dependencies

DuckDB 1.4.5 with `spatial` (only `zones.sql`).

## Links

Called by `src/prepare.py`, `src/build.py` and `src/analysis.py`; checked by `tests/test_prepare.py`, `tests/test_analysis.py` and `checks/full.py`.
Watch out: the reason names in `trips.sql` and the lists in `cleaning_log.sql` must stay equal - the
cleaning-log test fails if they drift.
