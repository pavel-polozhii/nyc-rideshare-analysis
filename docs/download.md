# Download

## Purpose

Finds which monthly trip files TLC has published and fetches the ones the analysis needs - the last 12
months plus September of every earlier year since 2019 - and the two zone files, into `raw/`. Whole files
only, one at a time, resumable, size-checked. A blocked or silent host is an error, never "nothing new".

## Location

- `src/settings.py` - `load(path=None) -> dict`: reads `config/settings.yaml` (default path relative to
  the repo root, not the working directory).
- `src/download.py` - the module below; CLI `python -m src.download`.
- Standard library only (`urllib.request`), no extra dependency.

## API

| Name | Signature | What it does |
|---|---|---|
| `Probe` | dataclass: `state`, `size`, `last_modified` | `state` is one of `"published"`, `"not_published"`, `"blocked"`, `"error"` |
| `probe` | `probe(url, cfg) -> Probe` | One HEAD request. `200` → `published` with `Content-Length` and `Last-Modified`. `403` whose `Server` header equals `download.not_published_server` (`AmazonS3`) → `not_published`. `403` whose `Server` equals `download.blocked_server` (`CloudFront`) → `blocked`. Anything else, or no answer (timeout, connection error) → `error`. Header names compared case-insensitively. |
| `latest_published` | `latest_published(cfg, probe_fn=probe, sleep=time.sleep) -> str` | Starts at `source.known_published`; that month must probe `published`. Then probes the following months one by one until one is `not_published`; returns the last `published` one (`"YYYY-MM"`). `blocked`/`error` → wait `retry_pause_s` and probe the same month again, at most `retries` times, then `DownloadError`. |
| `needed_months` | `needed_months(latest, cfg) -> list[str]` | The `window_months` months ending at `latest`, plus `trend_month` of every year from `trend_first_year` whose month is not inside the window and not after `latest`. Sorted ascending, no duplicates. For `2026-09`: `2019-09 … 2025-09` (7) + `2025-10 … 2026-09` (12) = 19. |
| `fetch` | `fetch(url, dest, cfg, sleep=time.sleep) -> str` | Downloads one file. Returns `"skipped"` when `dest` exists and its sidecar `dest + ".meta.json"` has the same `size` and `last_modified` as the fresh probe; otherwise `"downloaded"`. Streams into `dest + ".part"`; if a `.part` exists, resumes with `Range: bytes=<part size>-` and expects `206`. On completion the `.part` size must equal the probed size, else `DownloadError` (the `.part` is kept for resume, `dest` is not created). On success: rename `.part` → `dest`, write the sidecar `{"url", "size", "last_modified"}`. If the probe says `not_published` → `DownloadError` ("not published"). `blocked`, `error`, or a connection broken mid-stream → wait `retry_pause_s`, retry (resuming), at most `retries` retries, then `DownloadError`. A changed `last_modified` (file republished) discards the old file and `.part` and downloads afresh. |
| `run` | `run(cfg, sleep=time.sleep) -> dict` | `latest_published` → `needed_months` → `fetch` each trip file (`raw/fhvhv_tripdata_YYYY-MM.parquet`), then the zone lookup and the zone shapes (`raw/taxi_zone_lookup.csv`, `raw/taxi_zones.zip`), sleeping `pause_between_files_s` between files. Returns `{"latest": ..., "months": [...], "files": {name: "downloaded"/"skipped"}}`. |
| `DownloadError` | exception | Any failure above; the CLI prints it and exits non-zero. |

Every request sends `User-Agent: source.user_agent` and uses `download.timeout_s`. No constant lives in
the code: URLs, paths, sizes, pauses and retry counts come from `cfg`. `raw_dir` is relative to the repo
root.

## Examples

```bash
.venv/bin/python -m src.download
```

## Dependencies

`config/settings.yaml` (`source`, `download`, `period`).

## Links

Used by the preparation step (reads `raw/`) and by the scheduled GitHub run (new month only). The HEAD
rule "no answer is not 'published'" and the retry list follow an earlier private project of the author;
the approach is repeated here, not imported.
