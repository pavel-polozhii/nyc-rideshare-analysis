"""The weekly scheduled run: finds the next TLC month, checks it on itself, rebuilds and writes the sheet
(docs/refresh.md)."""
import argparse
import calendar
import datetime as dt
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd

from src import build, download, prepare, settings, write

STATES = ("nothing_new", "dry_run", "written")
RESULT_PREFIX = "refresh-result"        # the CLI's last stdout line: `refresh-result state=<state> month=<month>`
LOG_TOTAL_KIND, LOG_KEPT, LOG_DROPPED, LOG_EXCLUDED = "in", "kept", "dropped", "excluded"
COUNT_SUFFIX = "_n"                     # a measure `x` has its count column `x_n` and exclusion reasons `x_*`


class RefreshError(Exception):
    """Every red outcome of the weekly run; the CLI prints it and exits 1."""


@dataclass
class Result:
    state: str                          # one of STATES
    month: str | None
    message: str


def _monthly_dir(cfg, monthly_dir=None) -> Path:
    return Path(monthly_dir or settings.REPO_ROOT / cfg["prepare"]["monthly_dir"])


def stored_months(cfg, monthly_dir=None) -> list[str]:
    """Months present in the monthly folder, sorted (none when the folder is missing)."""
    folder = _monthly_dir(cfg, monthly_dir)
    return build.stored_months(folder) if folder.is_dir() else []


def stale(newest, today, cfg) -> str | None:
    """None while the newest data month is young enough; otherwise a one-line reason."""
    year, number = map(int, newest.split("-"))
    last_day = dt.date(year, number, calendar.monthrange(year, number)[1])
    age = (today - last_day).days
    limit = cfg["freshness"]["max_age_days"]
    if age <= limit:
        return None
    return (f"newest data month is {newest} (ends {last_day}), {age} days old on {today}; "
            f"allowed {limit} days")


def _outside(bounds, value):
    return not bounds[0] <= value <= bounds[1]


def _log_problems(month, log, by_area, cfg) -> list[str]:
    problems = []
    kind = lambda k: log[log["kind"] == k]
    total_in = int(kind(LOG_TOTAL_KIND)["rows"].sum())
    kept, dropped = int(kind(LOG_KEPT)["rows"].sum()), int(kind(LOG_DROPPED)["rows"].sum())
    if total_in != kept + dropped:
        problems.append(f"{month}: log rows in {total_in} != kept {kept} + dropped {dropped}")
    measures = [c[:-len(COUNT_SUFFIX)] for c in by_area.columns if c.endswith(COUNT_SUFFIX)]
    for company in cfg["companies"].values():
        mine = log[log["company"] == company]
        kept_rows = int(mine[mine["kind"] == LOG_KEPT]["rows"].sum())
        excluded = mine[mine["kind"] == LOG_EXCLUDED]
        for measure in measures:
            n = int(by_area[by_area["company"] == company][measure + COUNT_SUFFIX].sum())
            gone = int(excluded[excluded["reason"].str.startswith(measure + "_")]["rows"].sum())
            if kept_rows != n + gone:
                problems.append(f"{month} {company}: {measure} kept {kept_rows} != n {n} + excluded {gone}")
    return problems


def _total_problems(month, by_area, cfg) -> list[str]:
    checks, s = cfg["new_month_checks"], by_area.sum(numeric_only=True)
    ratios = [("driver_share", "driver pay / fare", s["driver_pay_sum"], s["fare_sum"]),
              ("tip_share", "tips / fare", s["tips_sum"], s["fare_sum"]),
              ("fare_per_mile_usd", "fare per mile", s["fare_sum"], s["miles_sum"])]
    problems = []
    for key, label, top, bottom in ratios:
        if not bottom:
            problems.append(f"{month}: no {label} (nothing to divide by)")
        elif _outside(checks[key], top / bottom):
            problems.append(f"{month}: {key} {top / bottom:.4f} ({label}) outside {checks[key]}")
    if s["wait_n"]:
        wait = s["wait_sum_s"] / s["wait_n"] / 60
        if _outside(checks["avg_wait_min"], wait):
            problems.append(f"{month}: avg_wait_min {wait:.2f} outside {checks['avg_wait_min']}")
    return problems


def check_new_month(month, monthly_dir, raw_file, cfg) -> list[str]:
    """Problems of a freshly prepared month (empty = fine); see docs/refresh.md."""
    folder = Path(monthly_dir) / month
    by_area = pd.read_csv(folder / "by_area.csv")
    by_zone = pd.read_csv(folder / "by_zone.csv")
    log = pd.read_csv(folder / "cleaning_log.csv")
    con = duckdb.connect()
    try:
        raw = dict(prepare.run_sql(con, "raw_counts", {"raw_file": str(raw_file)}).execute(
            "SELECT code, n FROM raw_counts").fetchall())
    finally:
        con.close()
    problems = []
    for code, company in cfg["companies"].items():
        trips = int(by_area[by_area["company"] == company]["trips"].sum())
        if trips != raw.get(code, 0):
            problems.append(f"{month} {company}: trips in by_area {trips} != rows of {code} in raw {raw.get(code, 0)}")
    problems += _log_problems(month, log, by_area, cfg)
    problems += _total_problems(month, by_area, cfg)
    for name, table in (("by_area", by_area), ("by_zone", by_zone)):
        limit = cfg["new_month_checks"]["max_rows"][name]
        if len(table) > limit:
            problems.append(f"{month}: {name} has {len(table)} rows, limit {limit}")
    return problems


def _default_deps():
    return {"probe": download.probe, "fetch": download.fetch, "prepare_month": prepare.prepare_month,
            "build": build.build, "write_tables": build.write_tables, "read_tables": write.read_tables,
            "write": write.write, "open_book": write.open_book, "sleep": time.sleep}


def _target_month(cfg, months, month):
    if month is None:
        return download.next_month(months[-1])
    if not prepare.MONTH_RE.fullmatch(month):
        raise RefreshError(f"--month must look like YYYY-MM, got {month!r}")
    return month


def _prepare_checked(d, cfg, month, raw_file, monthly_dir):
    """Prepare into a temporary folder, check it, and only then move it into the monthly folder."""
    monthly_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=monthly_dir.parent, prefix=".refresh-") as tmp:
        d["prepare_month"](raw_file, cfg, tmp)
        problems = check_new_month(month, tmp, raw_file, cfg)
        if problems:
            raise RefreshError(f"month {month} failed its checks, nothing written: " + "; ".join(problems))
        target = monthly_dir / month
        shutil.rmtree(target, ignore_errors=True)       # a pretend month of the same name is replaced
        os.replace(Path(tmp) / month, target)


def _fetch_all(d, cfg, month):
    files = download.targets([month], cfg)
    for i, (url, dest) in enumerate(files):
        if i:
            d["sleep"](cfg["download"]["pause_between_files_s"])
        d["fetch"](url, str(dest), cfg, sleep=d["sleep"])
    return files[0][1]


def _run(cfg, today, target, month, write_enabled, d) -> Result:
    monthly_dir = _monthly_dir(cfg)
    months = stored_months(cfg)
    if not months:
        raise RefreshError(f"no stored months in {monthly_dir}")
    wanted = _target_month(cfg, months, month)
    found = download.probe_month(wanted, cfg, d["probe"], d["sleep"])
    if found.state == "not_published":
        if month is not None:
            raise RefreshError(f"month {month} is not published")
        reason = stale(months[-1], today, cfg)
        if reason:
            raise RefreshError(f"no new month ({wanted} is not published) and data is too old: {reason}")
        return Result("nothing_new", None, f"{wanted} is not published yet; newest stored month {months[-1]}")
    raw_file = _fetch_all(d, cfg, wanted)
    _prepare_checked(d, cfg, wanted, raw_file, monthly_dir)
    now = dt.datetime.now(dt.timezone.utc)
    run_id = f"{now.strftime('%Y%m%dT%H%M%SZ')}-{wanted}"
    tables = d["build"](cfg, monthly_dir, raw_file.parent, run_id, now)
    sheets_dir = settings.REPO_ROOT / cfg["prepare"]["sheets_dir"]
    d["write_tables"](tables, sheets_dir)
    if not write_enabled:
        return Result("dry_run", wanted, f"{wanted} prepared and built, nothing written to Google (no key)")
    for warning in d["write"](d["open_book"](cfg, target), d["read_tables"](cfg, sheets_dir), cfg, run_id) or []:
        print(f"refresh: warning: {warning}", file=sys.stderr)
    return Result("written", wanted, f"{wanted} written to the {target} sheet, run_id {run_id}")


def run(cfg, today, target, *, month=None, write_enabled, deps=None) -> Result:
    """The steps of docs/refresh.md. `deps` replaces parts of the outside world (tests)."""
    d = {**_default_deps(), **(deps or {})}
    try:
        return _run(cfg, today, target, month, write_enabled, d)
    except (download.DownloadError, prepare.PrepareError, write.WriteError) as e:
        raise RefreshError(str(e)) from e


def main(argv=None) -> int:
    cfg = settings.load()
    parser = argparse.ArgumentParser(prog="python -m src.refresh")
    parser.add_argument("--month", help="pretend this published month is new (YYYY-MM)")
    parser.add_argument("--target", default="test", choices=list(cfg["sheets"]["targets"]))
    args = parser.parse_args(argv)
    try:
        result = run(cfg, dt.datetime.now(dt.timezone.utc).date(), args.target, month=args.month,
                     write_enabled=write.key_path(cfg).is_file())
    except RefreshError as e:
        print(f"refresh: {e}", file=sys.stderr)
        return 1
    print(result.message)
    print(f"{RESULT_PREFIX} state={result.state} month={result.month or ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
