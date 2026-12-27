# Uber vs Lyft in New York City

Where and when do riders wait longest for an Uber or a Lyft? How have service and prices at each company
changed over the past year? This project answers both questions using the city's open trip records. The
records cover every Uber and Lyft trip reported to the city, about 250 million in the last 12 months alone.

**Dashboard:** [NYC Uber vs Lyft on Tableau Public](https://public.tableau.com/app/profile/test7526/viz/NYCUbervsLyft/Service)
(two tabs: Service and Prices). It reads a Google Sheet written by this code. A weekly run
adds each new month after the city publishes it, so the dashboard can be ahead of the findings below.

## Findings

Analysis of Oct 2025 - Sep 2026, plus September 2025 for the year-over-year comparison, run on 2026-11-15. The dashboard always shows the latest 12 months and compares the latest month with the same month a year earlier, so its numbers move on from these. It shows averages and shares, not medians.

1. Uber's service slipped between September 2025 and September 2026; Lyft's changed far less. The share
   of requests where the car took more than 10 minutes to arrive: Uber 5.0% → 10.1%, Lyft 4.2% → 5.3%.
   The median wait: Uber 184 → 219 seconds, Lyft 213 → 214.
2. Among the boroughs, Uber slipped most in the Bronx, Brooklyn and Queens. Median Uber wait in the
   Bronx: 189 → 244 seconds (Lyft 217 → 221). In Brooklyn: 189 → 228 (Lyft 214 → 208). In Queens
   (excluding airports): 184 → 223 (Lyft 212 → 211). In Manhattan: 171 → 195.
3. Uber also slipped on early weekday mornings. From 5 to 7 am, its median wait rose from 215 to 273
   seconds; Lyft's rose from 240 to 249.
4. Lyft's price edge almost disappeared. For the same trips (same zones, hour and distance), Lyft
   charged 13% less than Uber in September 2025. In September 2026, it charged only 2% less.
5. Lyft's share of Uber and Lyft trips in Manhattan fell from 26.7% to 23.0%; outside Manhattan, it held at about 28.5%.

Context: before this rise, Uber's median wait had been falling for years. It was 243 seconds in
September 2021 and 174 in September 2024.

The medians come from `python -m src.analysis` run over the raw files (`data/analysis/medians.csv`).
The shares and the Lyft-vs-Uber prices come from the dashboard's own tables.

## Data

[NYC Taxi & Limousine Commission trip records](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page),
High Volume For-Hire Vehicle files, one Parquet file per month
([data dictionary](https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_hvfhs.pdf)).
Companies: Uber (`HV0003`) and Lyft (`HV0005`). Months: the last 12 published, plus every September since
2019 for the long-term trend. The data is published by the City of New York under its Open Data Law and
provided as is. The TLC states that it makes no representations as to the data's accuracy. This project is not
affiliated with or endorsed by the TLC or the City.

## Definitions

- **Wait** = arrival of the car (`on_scene_datetime`) minus the request time. The data dictionary
  describes `on_scene_datetime` as a field for wheelchair-accessible trips. In the files, it is filled
  in for every Uber trip. From September 2025, it is filled in for almost every Lyft trip.
  In earlier Septembers, Lyft left it empty for over 99.6% of trips. Lyft waits are included from
  August 2025 on (`config/settings.yaml`). Of this project's months, the first with Lyft waits is September 2025.
- **Long wait** = over 10 minutes. The dashboard shows the average wait and the share of long waits;
  the medians above are only in this README.
- **Time to pickup** = pickup time minus request time. It is comparable across all years, except that
  Lyft has recorded pickup time differently since May 2026.
- **Uber's wait trend starts in 2021**: from 2020 to 2021, the time between arrival and pickup halved
  while waits jumped. This suggests that arrival time was recorded differently before 2021
  (`docs/data-notes.md`).
- **Same trip** (for prices) = same pickup zone, drop-off zone, hour, day type (weekday or weekend)
  and half-mile distance band.
- **Month** = the month of the file. In each file, 0.00-0.03% of trips were requested in a neighboring
  month; they stay in that file and are flagged.

## What is cleaned and why

Trips are never deleted. Each measure skips the trips it cannot use. Every skip is counted in the
Cleaning log at the bottom of each dashboard tab. For Oct 2025 - Sep 2026 (253.4 million Uber and Lyft trips):

| Reason | Trips | Why |
|---|---|---|
| Arrival before request | 4,486,103 | a negative wait is impossible |
| Pickup before request | 3,184,378 | the same for time to pickup |
| Access-A-Ride trips | 243,207 | pre-booked MTA trips, not on-demand rides |
| Negative fare | 74,447 | not a price |
| Zero or missing miles | 28,767 | no price per mile |
| Time to pickup over 2 hours | 1,607 | longer than any real wait for a ride |
| Wait over 2 hours | 981 | the same |
| Negative driver pay | 133 | not a payment |
| No arrival time | 3 | nothing to measure |

## How to run

Python 3.13 and DuckDB; every threshold and mapping is in `config/settings.yaml`.

```bash
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m src.download   # the needed months and the zone files into raw/ (about 9 GB)
.venv/bin/python -m src.prepare    # raw/ -> data/monthly/
.venv/bin/python -m src.build      # data/monthly/ + raw/ zone files -> data/sheets/
.venv/bin/python -m src.analysis   # raw/ -> data/analysis/ (the README medians)
.venv/bin/python -m src.write --target test   # data/sheets/ -> a Google Sheet (needs a service-account key and the sheet ID in SHEET_ID_TEST)
.claude/check.sh                   # tests on the small sample in tests/fixtures/
```

This repository is a published snapshot of a separate private working repository. In that repository, a weekly GitHub Actions run
checks for a new month, tests it and writes it to the Google Sheet (`docs/refresh.md`). The first month added this way
was October 2026.

## How this was built

I designed this project and ran it as a product. The requirements, the plan, the acceptance rules and
every decision are mine. The code was written by Claude, Anthropic's AI model, working from that plan.
I also set the rules Claude works by. Work moves on only when it passes measurable checks. Every fix comes
with a test that would have caught the bug. Nothing ships until it passes those checks and I have
reviewed it myself. Claude is credited as co-author on every code commit.

## License

Code: MIT (`LICENSE`). Data: see the Data section above.
