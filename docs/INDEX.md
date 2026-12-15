# Index

| Path | What it is |
|---|---|
| `README.md` | Public page: question, findings, data, definitions, how to run |
| `LICENSE` | MIT |
| `config/settings.yaml` | Every threshold, mapping and constant |
| `src/download.py` | Finds published months by HEAD and fetches whole files with resume - `docs/download.md` |
| `docs/download.md` | Downloader contract: API, answers of the host, retries |
| `src/__init__.py` | Empty; makes `src/` one package (`python -m src.download`) |
| `src/prepare.py` | Raw month -> monthly aggregates and cleaning log; `python -m src.prepare` - `docs/prepare.md` |
| `src/build.py` | Sheet tables from stored months; `python -m src.build` - `docs/prepare.md` |
| `src/write.py` | Sheet tables -> Google Sheet through hidden drafts and one atomic switch; `python -m src.write` - `docs/write.md` |
| `sql/zone_area.sql` | Lookup zone -> area |
| `sql/raw_counts.sql` | Raw rows per license code |
| `sql/trips.sql` | Per-trip reasons, flags, hour, dow, day type |
| `sql/metrics.sql` | Per-trip metric contributions |
| `sql/by_area.sql` | Monthly by_area aggregate |
| `sql/by_zone.sql` | Monthly by_zone aggregate |
| `sql/price_match.sql` | Monthly price_match aggregate |
| `sql/wait_by_price.sql` | Monthly wait_by_price aggregate |
| `sql/cleaning_log.sql` | Monthly cleaning log |
| `sql/medians.sql` | Monthly medians of wait and pickup by slice |
| `sql/zones.sql` | Zones with area and centroid |
| `sql/build_by_area.sql` | Sheet by_area from monthly files |
| `sql/build_by_zone.sql` | Sheet by_zone from monthly files |
| `sql/build_trend.sql` | Sheet trend from September files |
| `sql/build_price_match.sql` | Sheet price_match from monthly files, with `period` |
| `sql/build_wait_by_price.sql` | Sheet wait_by_price from monthly files, with `period` |
| `sql/build_cleaning_log.sql` | Sheet cleaning_log from monthly logs |
| `src/analysis.py` | Raw months -> README medians (`medians.csv`, `meta.csv`); `python -m src.analysis` - `docs/analysis.md` |
| `src/settings.py` | `load()` - reads `config/settings.yaml` |
| `tests/test_download.py` | Contract tests for the downloader; fake data host and fixtures in `tests/conftest.py` |
| `tests/test_prepare.py` | Contract tests for prepare/build on the sample |
| `tests/oracle.py` | Independent recount from raw rows; used by tests and `checks/full.py` |
| `tests/fixtures/make_sample.py` | Builds the sample `tests/fixtures/raw/` from `raw/` |
| `tests/fixtures/make_invented.py` | Builds `tests/fixtures/invented/` - invented rows for reasons absent from real data |
| `tests/__init__.py`, `tests/fixtures/__init__.py`, `checks/__init__.py` | Empty package files |
| `tests/test_write.py` | Contract tests for the sheet writer |
| `tests/fake_sheets.py` | Fake Google Sheet for the writer tests |
| `docs/write.md` | Sheet writer contract |
| `src/refresh.py` | Weekly run: next month -> checks -> sheet tables -> Google Sheet; `python -m src.refresh` - `docs/refresh.md` |
| `.github/workflows/refresh.yml` | Weekly schedule and manual button for the refresh run (working repository only, not published) - `docs/refresh.md` |
| `docs/refresh.md` | Weekly scheduled run contract |
| `tests/test_refresh.py` | Contract tests for the weekly run |
| `checks/full.py` | Full-data recount after a real run; report in `checks/full-report.txt` |
| `checks/sheet_live.py` | Writer guarantees on the real TEST Google Sheet; report `checks/sheet-live-report.txt` |
| `docs/data-notes.md` | Facts measured on the raw files; why the definitions are what they are |
| `docs/prepare.md` | Prepare/build contract: definitions, monthly outputs, sheet tables |
| `.claude/check.sh` | Test runner: pytest with the project's virtualenv |
| `docs/sql.md` | What each SQL file needs and produces |
| `docs/tests.md` | Every test file and check, and how they are run |
| `docs/analysis.md` | README medians contract |
| `tests/test_analysis.py` | Contract tests for the README medians |
