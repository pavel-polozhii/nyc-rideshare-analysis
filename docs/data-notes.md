# Data notes

Facts measured on the 19 downloaded files (Septembers 2019–2025, Oct 2025 – Sep 2026), Uber
(`HV0003`) and Lyft (`HV0005`) only, verified 2026-11-10 with DuckDB queries over the raw files.
They decide the definitions in `docs/prepare.md`.

## Fill rates

- `request_datetime`, `pickup_datetime`: never null, both companies, every month (verified).
- `on_scene_datetime`: Uber always filled. Lyft 99.6–99.98% null in Septembers 2019–2024, 0% null
  from 2025-09 on (2 null rows in 2026-09) (verified). The data dictionary calls the field
  "Accessible Vehicles-only"; the data does not bear that out.
- On-scene time in 1970 (placeholder): 0 rows for Uber and Lyft in all 19 files (verified; it occurs
  only for `HV0002`, which is dropped).
- Null fare, pay or tips: 0 rows in all 19 files (verified).

## Timestamps are not rounded

Share of request times on exactly :00 seconds: 1.7–3.8% for Uber and 2.1–3.2% for Lyft in every year
(verified). A minute-rounded field would give 100%, so request times keep their seconds in all years.

## Requests from neighbouring months

0.00–0.03% of a file's trips were requested in another month (verified). `month` is the file month;
those trips are flagged `request_other_month`.

## Wait trend: the on-scene time changed meaning in 2021

September medians, Uber, in seconds (verified; exclusions as in `docs/prepare.md`):

| Year | Request → on scene | Request → pickup | On scene → pickup | Trips with on scene = pickup |
|---|---|---|---|---|
| 2019 | 102 | 222 | 102 | 0.7% |
| 2020 | 133 | 237 | 97 | 0.9% |
| 2021 | 243 | 303 | 46 | 5.1% |
| 2022 | 227 | 285 | 41 | 5.5% |
| 2023 | 204 | 259 | 38 | 5.0% |
| 2024 | 174 | 230 | 39 | 6.3% |
| 2025 | 184 | 239 | 39 | 6.4% |
| 2026 | 219 | 274 | 39 | 6.1% |

From 2020 to 2021 the time from arrival to pickup halved (97 → 46 s) while request → pickup grew by
66 s and request → arrival by 110 s; arrivals before the request jumped from 17,678 to 212,606
(verified). The arrival time was recorded differently from 2021 (assumption: closer to pickup). The
Uber wait trend is therefore comparable only from 2021; request → pickup is comparable over all years.

## Money

- Driver pay above the base fare (among money-valid trips): Uber 12–30%, Lyft 5–14% per month;
  August 2026 - Uber 19.6%, Lyft 5.3% (verified).
- Negative fares in every year: Uber 420–50,669 per month (2026-09: 2,543), Lyft 10–149 (verified).
- Negative driver pay: Uber 1–324 per month, Lyft 0 in all files (verified).
- Zero or missing miles: Uber 1,144–15,218, Lyft 133–763 per month (verified).

## Time-order problems

- Arrival before request: Uber 128,889–297,845 per month from 2021, Lyft ~89,000–116,000 per month
  once the field is filled (verified).
- Pickup before request: Uber ~150,000–197,000 per month in the window, Lyft ~69,000–108,000
  (August 2026: Uber 164,805, Lyft 68,750) (verified).
- Of those, Access-A-Ride trips: Uber 0–2, Lyft 213–330 per month (verified) - the pre-booked MTA
  trips do not explain early pickups.
- `access_a_ride_flag = 'Y'`: 0 trips before 2024; Uber ~13,000–15,000 and Lyft ~5,800–6,900 per month
  since (verified).
- Waits / times to pickup over 2 hours: tens per month, up to 742 (Uber, 2025-12) (verified).

## Zones and companies

- Airport ids match the lookup: 1 - Newark Airport (borough `EWR`), 132 - JFK Airport, 138 -
  LaGuardia Airport (both `Queens`) (verified).
- 264 (`Unknown`) and 265 (`N/A`, "Outside of NYC") have no borough; 238–933 trips per month start
  there (verified).
- Other license codes: `HV0002` and `HV0004` in 2019, `HV0004` in 2020–2021, none since (verified).

## Trips per month

August 2026: Uber 14,800,058, Lyft 5,693,422 (verified). Uber 8.8–16.0 million and Lyft 3.1–6.8
million per month across the 19 files (verified).
