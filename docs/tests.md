# Tests and checks

Files: `tests/test_download.py`, `tests/conftest.py`, `tests/test_prepare.py`, `tests/oracle.py`,
`tests/fixtures/make_sample.py`, `tests/fixtures/make_invented.py`, `tests/test_write.py`,
`tests/fake_sheets.py`, `tests/test_refresh.py`, `tests/test_analysis.py`, `tests/__init__.py`, `tests/fixtures/__init__.py`,
`checks/__init__.py`, `checks/full.py`, `checks/sheet_live.py`.

## Purpose

Every test was written before the code it checks, from the contract in `docs/*.md`, by someone other
than the code's author; the code may not change them. Expected numbers come from an independent recount
of raw rows (`tests/oracle.py`), never from the code under test.

## Location

| File | What it is |
|---|---|
| `tests/test_download.py` | Downloader contract (`docs/download.md`) against `tests/conftest.py`'s scripted local HTTP host |
| `tests/conftest.py` | The fake data host: statuses, `Server` header, Range, dropped connections |
| `tests/test_prepare.py` | Prepare/build contract (`docs/prepare.md`) on the sample: every monthly cell, `price_match` and `wait_by_price` cell by cell, bands adding up to `by_area`, sheet tables after the CSV round trip with the year-ago month and `period`, eight slices, cleaning log, refusals |
| `tests/oracle.py` | Independent recount of every number from raw rows, including same-trip prices and price bands; also used by `checks/full.py` |
| `tests/fixtures/make_sample.py` | Builds `tests/fixtures/raw/` (real rows: 2,000 per company and month + edge cases + the five busiest same-trip cells, so the price tests are not empty) |
| `tests/fixtures/make_invented.py` | Builds `tests/fixtures/invented/` (invented rows for reasons absent from real data) |
| `tests/test_write.py` | Sheet writer contract (`docs/write.md`), incl. drafts removed after a write and a failed removal being only a warning |
| `tests/fake_sheets.py` | Fake Google Sheet: atomic batch updates, grid limits, `deleteSheet`, injectable faults |
| `tests/test_refresh.py` | Weekly run contract (`docs/refresh.md`) with the fake host and the fake sheet |
| `tests/test_analysis.py` | README medians contract (`docs/analysis.md`): every row recounted by `tests/oracle.py` and an exact median; invented half case, bands, Lyft before `wait_from`, errors |
| `tests/__init__.py`, `tests/fixtures/__init__.py`, `checks/__init__.py` | Empty package files, so everything imports `tests.oracle` the same way |
| `checks/full.py` | The recount on all raw files after a real run (window months of `by_area` only); report `checks/full-report.txt` |
| `checks/sheet_live.py` | The writer on the real TEST sheet (needs the key and `SHEET_ID_TEST`); report `checks/sheet-live-report.txt` |

## Examples

```bash
.claude/check.sh                                   # all tests (~20 s)
.venv/bin/python -m tests.fixtures.make_sample     # rebuild the sample from raw/
.venv/bin/python -m checks.full                    # full-data check, needs raw/ and a run of prepare + build
SHEET_ID_TEST=<id> .venv/bin/python -m checks.sheet_live   # writer on the real TEST sheet, ~6 min (waits for Google's read quota)
```

## Dependencies

pytest, DuckDB, pandas; the sample in `tests/fixtures/`.

## Links

Run by `.claude/check.sh`, by hand and on a clean checkout.
