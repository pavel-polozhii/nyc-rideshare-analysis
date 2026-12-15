"""Builds the eight sheet tables from the stored monthly aggregates (docs/prepare.md)."""
import datetime as dt
import sys
import zipfile
from pathlib import Path

import duckdb
import pandas as pd

from src import settings
from src.prepare import (MONTH_RE, PRICE_BANDS, PrepareError, fetch_frame, load_zone_area, lookup_name, shapes_name,
                         write_csv)

TABLES = ["by_area", "by_zone", "zones", "trend", "price_match", "wait_by_price", "cleaning_log", "meta"]


def stored_months(monthly_dir):
    return sorted(p.name for p in Path(monthly_dir).iterdir()
                  if p.is_dir() and MONTH_RE.fullmatch(p.name) and (p / "by_area.csv").is_file())


def _files(monthly_dir, months, name):
    return [str(Path(monthly_dir) / m / f"{name}.csv") for m in months]


def year_ago_month(newest, months_back):
    """The month `months_back` before `newest` (`YYYY-MM`)."""
    index = int(newest[:4]) * 12 + int(newest[5:]) - 1 - months_back
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def shapefile_path(zip_path):
    """GDAL path of the one .shp inside the zone-shapes zip."""
    with zipfile.ZipFile(zip_path) as z:
        shp = [n for n in z.namelist() if n.lower().endswith(".shp")]
    if len(shp) != 1:
        raise PrepareError(f"{zip_path}: expected one shapefile, found {shp}")
    return f"/vsizip/{zip_path}/{shp[0]}"


def build(cfg, monthly_dir, raw_dir, run_id, now):
    """The eight sheet tables; `now` is a timezone-aware datetime for meta.built_at."""
    months = stored_months(monthly_dir)
    if not months:
        raise PrepareError(f"no stored months in {monthly_dir}")
    p = cfg["period"]
    window = months[-p["window_months"]:]
    year_ago = year_ago_month(months[-1], p["year_ago_months"])
    if year_ago not in months or year_ago in window:
        year_ago = None
    sheet_months = ([year_ago] if year_ago else []) + window
    trend = [m for m in months
             if int(m[5:]) == p["trend_month"] and int(m[:4]) >= p["trend_first_year"]]
    raw_dir = Path(raw_dir)
    con = duckdb.connect()
    try:
        # INSTALL is a no-op where the extension exists; a fresh GitHub runner has none, and
        # LOAD alone failed there on 2026-11-15 (trial weekly run 43745036681).
        con.execute("INSTALL spatial")
        con.execute("LOAD spatial")
        load_zone_area(con, cfg, raw_dir / lookup_name(cfg))
        z = cfg["zones"]
        tables = {
            "by_area": fetch_frame(con, "build_by_area", {"files": _files(monthly_dir, sheet_months, "by_area"),
                                                          "year_ago": year_ago}),
            "by_zone": fetch_frame(con, "build_by_zone", {"files": _files(monthly_dir, window, "by_zone")}),
            "zones": fetch_frame(con, "zones", {"shapes": shapefile_path((raw_dir / shapes_name(cfg)).resolve()),
                                                "source_crs": z["source_crs"], "target_crs": z["target_crs"]}),
            "trend": fetch_frame(con, "build_trend", {"files": _files(monthly_dir, trend, "by_area")}),
            "price_match": fetch_frame(con, "build_price_match", {
                "files": _files(monthly_dir, sheet_months, "price_match"), "year_ago": year_ago}),
            "wait_by_price": fetch_frame(con, "build_wait_by_price", {
                "files": _files(monthly_dir, sheet_months, "wait_by_price"), "year_ago": year_ago,
                "band_order": PRICE_BANDS}),
            "cleaning_log": fetch_frame(con, "build_cleaning_log", {
                "files": _files(monthly_dir, sorted(set(window) | set(trend)), "cleaning_log")}),
        }
    finally:
        con.close()
    built_at = now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tables["meta"] = pd.DataFrame({
        "key": ["data_month", "period_start", "period_end", "source", "built_at", "run_id"],
        "value": [months[-1], window[0], window[-1], cfg["source"]["description"], built_at, run_id]})
    return {name: tables[name] for name in TABLES}


def write_tables(tables, out_dir):
    """One CSV per table, `<name>.csv`."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, frame in tables.items():
        write_csv(frame, out_dir / f"{name}.csv")


def main():
    cfg = settings.load()
    now = dt.datetime.now(dt.timezone.utc)
    try:
        tables = build(cfg, settings.REPO_ROOT / cfg["prepare"]["monthly_dir"],
                       settings.REPO_ROOT / cfg["download"]["raw_dir"], now.strftime("%Y%m%dT%H%M%SZ"), now)
    except PrepareError as e:
        print(f"build: {e}", file=sys.stderr)
        return 1
    write_tables(tables, settings.REPO_ROOT / cfg["prepare"]["sheets_dir"])
    print("built " + ", ".join(f"{k}:{len(v)}" for k, v in tables.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
