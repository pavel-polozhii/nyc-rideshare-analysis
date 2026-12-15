# Prepare

## Purpose

Turns one raw monthly trip file into small, additive monthly aggregates and a cleaning log, and builds
the eight sheet tables from the stored monthly aggregates. Every number on the dashboard comes from here,
so every definition below is the only one: tests recount them from raw rows.

## Location

- `src/prepare.py` - Python driver; `python -m src.prepare` prepares every month present in `raw/`.
- `src/build.py` - builds the sheet tables from `data/monthly/`; `python -m src.build` writes them to
  `data/sheets/*.csv` (not in git).
- `sql/*.sql` - every query as its own file, run by DuckDB (per month: `zone_area`, `raw_counts`,
  `trips` = per-trip reasons and flags, `metrics` = per-trip metric contributions, `by_area`, `by_zone`,
  `price_match`, `wait_by_price`, `cleaning_log`; build: `build_*`, `zones`); parameters are bound (`$name`) or come from
  temporary tables loaded from `config/settings.yaml`, never pasted constants.

## API

| Name | Signature | What it does |
|---|---|---|
| `prepare_month` | `prepare_month(raw_file, cfg, out_dir) -> dict[str, DataFrame]` | Reads one raw trip parquet (its month from the file name `fhvhv_tripdata_YYYY-MM.parquet`) and the zone lookup next to it; returns and writes `by_area`, `by_zone`, `price_match`, `wait_by_price`, `cleaning_log` CSVs and `source.json` into `out_dir/YYYY-MM/` (overwriting that month only). |
| `prepare_all` | `prepare_all(cfg, raw_dir=None, out_dir=None) -> list[str]` | `prepare_month` for every trip file in `raw_dir` (default `download.raw_dir`) into `out_dir` (default `prepare.monthly_dir`); returns the months done, sorted. Before doing anything it checks that every trip file has its download sidecar; a file without one (incomplete download) raises `PrepareError` and nothing is written. |
| `build` | `build(cfg, monthly_dir, raw_dir, run_id, now) -> dict[str, DataFrame]` | The eight sheet tables below from the stored months (`raw_dir` only for the zone lookup and shapes); `now` is a timezone-aware datetime written to `meta.built_at`. |
| `write_tables` | `write_tables(tables, out_dir)` | One CSV per table (`<name>.csv`), header row, floats with full precision (`repr`). |

CSV rules: comma-separated, UTF-8, header row; counts (`trips`, `*_n`, `*_over_10m`,
`trips_with_tip`, `rows`, `hour`, `dow`, `zone_id`, `year`) are integers without decimals; sums
(`*_sum*`) are floats that round-trip exact (`float(repr(x)) == x`) - a few timestamps carry fractions of
a second (verified: 19 values in 2024-09, 2026-01, 2026-02); a sum over no trips is `0`, never empty;
months as `YYYY-MM` text. Rows sorted by the grain columns in table order, numbers numerically,
text by code point (`meta` keeps the fixed key order below).

`PrepareError` - the module's exception for every refusal above and below. It is also raised when a
trip starts in a zone that is not in the lookup (the month is not written) and when `build` finds no
stored month. `build` finds the shapefile by scanning `taxi_zones.zip` for its one `.shp`; the CLI run
id is the UTC timestamp `YYYYMMDDTHHMMSSZ`. The sheet `cleaning_log` is sorted by month, company, kind,
reason.

## Definitions (constants from `config/settings.yaml`)

Rows: only `hvfhs_license_num` in `companies`; other codes are counted in the log (`other_company`) and
dropped. Everything below is per company.

- `month` - the month of the **file**, `YYYY-MM` (a file holds a few requests from neighbouring months;
  they stay in the file's month and are flagged `request_other_month`).
- `hour` (0–23), `dow` (ISO, 1 = Monday … 7 = Sunday) - from `request_datetime`, local time as in the
  file. `day_type` = `weekend` when `dow` in `calendar.weekend_dows`, else `weekday`.
- `zone_id` = `PULocationID`. `area`: `zones.airports` ids → `zones.area_airports`; `zones.unknown_ids` →
  `zones.area_unknown`; otherwise `zones.area_by_borough[borough]` from the lookup. Any lookup row
  that maps to nothing raises `PrepareError` before a month is processed - not a silent "unknown".
- **Wait** (`wait_*`) = `on_scene_datetime − request_datetime`, seconds. A trip counts in `wait_n` unless
  the first matching reason applies (one reason per trip, in this order): `wait_not_comparable`
  (the file month is before the company's `metrics.wait_from` - Uber before `2021-01`, Lyft before
  `2025-08`; `docs/data-notes.md`),
  `wait_no_on_scene` (null), `wait_epoch_on_scene` (year = `metrics.epoch_placeholder_year`),
  `wait_access_a_ride` (`access_a_ride_flag = metrics.access_a_ride_yes`), `wait_before_request` (on scene < request),
  `wait_over_max` (> `metrics.max_time_s`). `wait_sum_s` = sum of seconds; `wait_over_10m` = count
  with seconds > `metrics.long_wait_s`.
- **Time to pickup** (`pickup_*`) = `pickup_datetime − request_datetime`, same shape, reasons in order:
  `pickup_no_pickup` (null), `pickup_access_a_ride`, `pickup_before_request`, `pickup_over_max`. An empty
  on-scene time does **not** exclude a trip from it.
- **Money** (`money_*`): a trip is `money_ok` unless, in order: `money_null` (fare, pay or tips
  null), `money_negative_fare` (`base_passenger_fare < 0`), `money_negative_pay` (`driver_pay < 0`),
  `money_no_miles` (`trip_miles <= 0` or null). For `money_ok` trips: `money_n`,
  `fare_sum` (`base_passenger_fare`), `driver_pay_sum`, `tips_sum`, `trips_with_tip` (`tips > 0`),
  `miles_sum` (`trip_miles`).
- `trips` = all rows of the company.
- **Flags** (may overlap, never remove a trip): `driver_pay_over_fare` (money_ok and pay > fare),
  `pickup_before_request` (pickup < request, whatever the reason order says), `request_other_month`, `zone_unknown` (zone in `unknown_ids`).

- **Same trip** (for prices): trips of both `prices.pair` companies with `money_ok` and
  `shared_request_flag` not `prices.shared_yes`, grouped into cells: `PULocationID` × `DOLocationID` ×
  `hour` × `day_type` × distance bin `floor(trip_miles / prices.distance_bin_miles)`. A cell's distance
  band is the band of its bin's lower edge (`bin × distance_bin_miles`) in `prices.distance_bands`
  (labels `0-2`, `2-5`, `5-10`, `10+`); a trip's hour band is the band of `hour` in `prices.hour_bands`
  (labels `00-05`, `06-09`, `10-15`, `16-19`, `20-23`); `area` = area of the pickup zone.
- **Price match** (Lyft vs Uber on the same trips): only cells with at least `prices.min_trips_each`
  trips of each company. Per cell, with A = first company of `prices.pair`, B = second: `a_n` = A's
  trips, `a_fare_sum` = Σ A fare, `b_fare_at_a_mix_sum` = `a_n` × (Σ B fare / B trips), and the same for
  `driver_pay`. Column names use the lower-cased company names (`lyft_n`, `lyft_fare_sum`,
  `uber_fare_at_lyft_mix_sum`, `lyft_pay_sum`, `uber_pay_at_lyft_mix_sum`). Summed over cells into the
  grain below, so `SUM(lyft_fare_sum) / SUM(uber_fare_at_lyft_mix_sum)` is the Lyft/Uber price ratio
  on identical trips at any level of detail.
- **Price band** of a trip: its fare divided by the median fare (`quantile_cont(fare, 0.5)`) of its own
  company's same-trip cell, for same-trip-eligible trips in cells with at least
  `prices.band_cell_min_trips` trips of that company: `low` (< `prices.low_below`), `normal`, `high`
  (≥ `prices.high_from`). Every other trip (not eligible, in a smaller cell, or in a cell whose median
  fare is 0) is `unbanded`, so the bands always add up to the whole. Rows exist for every group with at
  least one trip, even when its `wait_n` is 0.

Details the code fixed (the contract left them open): a `shared_request_flag` that is empty counts as not
shared; trips of companies outside `prices.pair` are never same-trip eligible (so `unbanded`); the band
label of the last distance band is `<edge>+`, of hour bands `HH-HH` with the last one ending at 23; the
year-ago month is left out of the sheet tables when it is not stored or lies inside the window; `price_band`
order is `prepare.PRICE_BANDS`.

## Monthly outputs - `data/monthly/YYYY-MM/`

| File | Grain | Columns |
|---|---|---|
| `by_area.csv` | company × area × month × hour × dow | `company, area, month, hour, dow, day_type` + metrics |
| `by_zone.csv` | company × zone_id × hour × day_type | `company, zone_id, hour, day_type` + metrics |
| `price_match.csv` | month × area × dist_band × hour_band × day_type | `month, area, dist_band, hour_band, day_type, lyft_n, lyft_fare_sum, uber_fare_at_lyft_mix_sum, lyft_pay_sum, uber_pay_at_lyft_mix_sum` |
| `wait_by_price.csv` | company × area × month × hour × day_type × price_band | `company, area, month, hour, day_type, price_band, wait_n, wait_over_10m` (wait as defined above) |
| `cleaning_log.csv` | month × company × kind × reason | `month, company, kind, reason, rows` |
| `source.json` | - | `{"file", "size", "last_modified"}`: `file` = the raw file name, the other two from its sidecar |

Metrics, in this order: `trips, wait_n, wait_sum_s, wait_over_10m, pickup_n, pickup_sum_s,
pickup_over_10m, money_n, fare_sum, driver_pay_sum, tips_sum, trips_with_tip, miles_sum`. Only
non-empty groups are written. `cleaning_log` kinds: `in` (all rows in the file, `company = all`,
`reason = all`), `dropped` (`reason = other_company`, company = the raw code, one row per code present
in the file, none when there is none), `kept` (rows of the company, `reason = all`), `excluded` (one row
per company and wait / pickup / money reason, always written, `0` allowed), `flag` (one row per
company and flag, always written, `0` allowed).
Invariants: `in = Σ kept + Σ dropped`; for each measure `kept = n + Σ its excluded reasons`; summed over
`price_band`, `wait_by_price` equals `by_area`'s `wait_n` and `wait_over_10m` per company × area × hour ×
day_type. `price_band` sorts in the order `low`, `normal`, `high`, `unbanded`.

## Sheet tables - `src/build.py`

Window = the `period.window_months` newest stored months; year-ago month = the month
`period.year_ago_months` before the newest, when stored (`2025-09` for newest `2026-09`); trend months = `period.trend_month` of every
stored year from `period.trend_first_year` (the window's own September counts as a trend month too).

- `by_area` - monthly `by_area` rows of the window months and the year-ago month, concatenated, with a
  column `period` after `month`: `window` or `year_ago`. Columns: `company, area, month, period, hour,
  dow, day_type` + metrics.
- `price_match` - monthly `price_match` of the window and year-ago months, `period` after `month`.
- `wait_by_price` - monthly `wait_by_price` of the window and year-ago months, `period` after `month`.
- `by_zone` - monthly `by_zone` of the window months, summed over months.
- `zones` - `zone_id, zone, borough, area, lon, lat` for every lookup row; `lon`/`lat` = centroid of
  the zone's shape computed in the source system, then transformed `zones.source_crs` → `zones.target_crs` with `always_xy := true`; empty for
  zones without a shape.
- `trend` - `company, area, year` + metrics, from the trend months' `by_area`, summed over hour and dow.
- `cleaning_log` - monthly logs of the window and trend months, concatenated.
- `meta` - `key, value` rows in this order: `data_month` (newest stored month, `YYYY-MM`),
  `period_start` and `period_end` (first and last window month, `YYYY-MM`), `source`
  (`source.description` from settings), `built_at` (`now` as UTC ISO 8601, seconds, `Z`), `run_id`.

## Examples

```bash
.venv/bin/python -m src.prepare      # raw/ -> data/monthly/
.venv/bin/python -m src.build        # data/monthly/ -> data/sheets/
```

## Dependencies

DuckDB 1.4.5 with `spatial` (`build` installs it when missing, as on a fresh GitHub runner); `config/settings.yaml`; `raw/` from the downloader.

## Links

Read by the sheet writer and by `checks/full.py`; the column names are the contract with the dashboard.
