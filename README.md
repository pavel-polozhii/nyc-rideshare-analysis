# Uber vs Lyft in New York City

Where and when do riders wait longest for an Uber or a Lyft, and how did the two companies change over
the last year? This project answers that from the city's open trip records: every Uber and Lyft trip in
New York, about 250 million of them for the last 12 months alone.

**Dashboard:** [NYC Uber vs Lyft on Tableau Public](https://public.tableau.com/app/profile/test7526/viz/NYCUbervsLyft/Service)
(two tabs: Service and Prices). It refreshes daily from a Google Sheet that this code updates.

## Findings

Analysis of Oct 2025 - Sep 2026, run on 2026-11-15. Live numbers are on the dashboard.

1. Uber's service slipped in a year; Lyft's did not. September 2025 to September 2026, the share of
   requests where the car took over 10 minutes to arrive: Uber 5.0% → 10.1%, Lyft 4.2% → 5.3%.
   The median wait: Uber 184 → 219 seconds, Lyft 213 → 214.
2. It happened in the outer boroughs. Median Uber wait in the Bronx 189 → 244 seconds (Lyft 217 → 221),
   in Brooklyn 189 → 228 (Lyft 214 → 208); Manhattan 171 → 195.
3. And early in the morning. Weekdays 5-6 am, Uber's median wait went 215 → 273 seconds, Lyft's
   240 → 249. Weekend evenings 6-11 pm: Uber 214 → 245, Lyft 236 → 235.
4. Lyft raised prices; Uber did not. For the same trips (same zones, hour and distance) Lyft charged
   13% less than Uber in September 2025 and only 2% less in September 2026. On a fixed mix of trips
   Lyft's fares rose about 11% in the year, Uber's did not change. Lyft's share of Manhattan trips
   fell from 26.7% to 23.0%; outside Manhattan it held at about 28.5%.

Context: Uber's median wait had been falling for years - 243 seconds in September 2021, 174 in
September 2024 - before this rise.

The medians come from `python -m src.analysis` over the raw files (`data/analysis/medians.csv`); the
shares and the Lyft-vs-Uber prices are the dashboard's own tables; the 11% is a recount of the raw
September files with the September 2025 trip mix held fixed.

## Data

[NYC Taxi & Limousine Commission trip records](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page),
High Volume For-Hire Vehicle files, one Parquet file per month
([data dictionary](https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_hvfhs.pdf)).
Used here: Uber (`HV0003`) and Lyft (`HV0005`), the last 12 published months plus every September since
2019 for the long trend. The data is published by the City of New York under its Open Data Law and
provided as is; the TLC states it makes no representations as to its accuracy. This project is not
affiliated with or endorsed by the TLC or the City.

## Definitions

- **Wait** = arrival of the car (`on_scene_datetime`) minus the request time. The data dictionary
  describes `on_scene_datetime` as a field for wheelchair-accessible trips, but in the files it is
  filled for every Uber trip and, in the files from September 2025, for almost every Lyft trip; in
  the Septembers before that Lyft left it empty for over 99.6% of trips, so Lyft waits start in
  August 2025.
- **Long wait** = over 10 minutes. The dashboard shows the average wait and the share of long waits;
  the medians above are only in this README.
- **Time to pickup** = pickup minus request; comparable over all years, except that Lyft records the
  pickup time differently from May 2026.
- **Uber wait trend starts in 2021**: from 2020 to 2021 the time between arrival and pickup halved
  while waits jumped, so the arrival time was recorded differently before 2021 (`docs/data-notes.md`).
- **Same trip** (for prices) = same pickup zone, drop-off zone, hour, weekday or weekend and
  half-mile distance band.
- **Month** = the month of the file. 0.00-0.03% of a file's trips were requested in a neighbouring
  month; they stay in their file and are flagged.

## What is cleaned and why

Trips are never deleted; each measure skips the trips it cannot use, and every skip is counted in the
dashboard's Cleaning log. For Oct 2025 - Sep 2026 (253.4 million Uber and Lyft trips):

| Reason | Trips | Why |
|---|---|---|
| Arrival before request | 4,486,103 | a negative wait is impossible |
| Pickup before request | 3,184,378 | the same for time to pickup |
| Access-A-Ride trips | 243,207 | pre-booked MTA paratransit trips |
| Negative fare | 74,447 | not a price |
| Zero or missing miles | 28,767 | no price per mile |
| Time to pickup over 2 hours | 1,607 | longer than any real wait for a ride |
| Wait over 2 hours | 981 | the same |
| Negative driver pay | 133 | not a payment |
| No arrival time | 3 | nothing to measure |

## How to run

Python 3.13 and DuckDB; every threshold and mapping is in `config/settings.yaml`.

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m src.download   # the needed months and the zone files into raw/ (about 9 GB)
.venv/bin/python -m src.prepare    # raw/ -> data/monthly/
.venv/bin/python -m src.build      # data/monthly/ + raw/ zone files -> data/sheets/
.venv/bin/python -m src.analysis   # raw/ -> data/analysis/ (the README medians)
.claude/check.sh                   # tests on the small sample in tests/fixtures/
```

This repository is a published snapshot of the working repository. There, a weekly GitHub Actions run picks up
each new month (`docs/refresh.md`); it starts writing to the Google Sheet once the sheet key is added to the
secrets, and the snapshot here is republished from time to time.

## How this was built

I designed this analysis and ran it as a product: the requirements, the plan, the acceptance
rules and every decision are mine. The code was written by Claude, Anthropic's AI model,
working from that plan under rules I set: work moves on only when measured checks pass,
every fix comes with a test that would have caught it, and nothing ships until it passes
those checks, and no code ships until I have reviewed it myself. Claude is credited as co-author on every code commit; the monthly data
refresh is committed by GitHub Actions in the working repository.

## License

Code: MIT (`LICENSE`). Trip data: the City of New York, see Data above.
