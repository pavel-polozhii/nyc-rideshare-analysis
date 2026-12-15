"""README medians straight from the raw trip files, month by month (docs/analysis.md)."""
import argparse
import datetime as dt
import sys
from pathlib import Path

import duckdb
import pandas as pd

from src import settings
from src.prepare import (PrepareError, _load_params, _table, fetch_frame, load_zone_area, lookup_name,
                         run_sql, trip_file_pattern, write_csv)

COLUMNS = ["measure", "company", "month", "slice_kind", "slice", "n", "median_s"]


def _load_time_bands(con, cfg):
    bands = cfg["analysis"]["time_bands"]
    _table(con, "time_bands", pd.DataFrame({
        "label": [b["label"] for b in bands], "day_type": [b["day_type"] for b in bands],
        "lo": [int(b["hours"][0]) for b in bands], "hi": [int(b["hours"][1]) for b in bands]}))


def month_medians(raw_file, month, cfg, lookup):
    """Medians rows of one raw file as a DataFrame; only this file is read."""
    con = duckdb.connect()
    try:
        load_zone_area(con, cfg, lookup)
        _load_params(con, cfg, month)
        _load_time_bands(con, cfg)
        run_sql(con, "trips", {"raw_file": str(raw_file)})
        return fetch_frame(con, "medians")
    finally:
        con.close()


def analyse(cfg, raw_dir, out_dir):
    raw_dir = Path(raw_dir)
    if not raw_dir.is_dir():
        raise PrepareError(f"raw folder not found: {raw_dir}")
    pattern = trip_file_pattern(cfg)
    files = sorted((m.group(1), p) for p in raw_dir.iterdir() if (m := pattern.fullmatch(p.name)))
    if not files:
        raise PrepareError(f"no trip files in {raw_dir}")
    lookup = raw_dir / lookup_name(cfg)
    if not lookup.is_file():
        raise PrepareError(f"no zone lookup ({lookup.name}) in {raw_dir}")
    parts = [month_medians(p, month, cfg, lookup) for month, p in files]
    medians = pd.concat(parts, ignore_index=True)[COLUMNS]
    medians = medians.sort_values(COLUMNS[:5], kind="stable").reset_index(drop=True)
    months = [m for m, _ in files]
    window = months[-cfg["period"]["window_months"]:]
    meta = pd.DataFrame({"key": ["run_date", "period_start", "period_end", "months"],
                         "value": [dt.datetime.now(dt.timezone.utc).date().isoformat(), window[0], window[-1],
                                   str(len(months))]})
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_csv(medians, out_dir / "medians.csv")
    write_csv(meta, out_dir / "meta.csv")
    return medians, meta


def main(argv=None):
    cfg = settings.load()
    ap = argparse.ArgumentParser(prog="python -m src.analysis", description=__doc__)
    ap.add_argument("--raw-dir", default=str(settings.REPO_ROOT / cfg["download"]["raw_dir"]))
    ap.add_argument("--out", default=str(settings.REPO_ROOT / cfg["analysis"]["out_dir"]))
    args = ap.parse_args(argv)
    try:
        medians, _ = analyse(cfg, args.raw_dir, args.out)
    except PrepareError as e:
        print(f"analysis: {e}", file=sys.stderr)
        return 1
    print(f"wrote {len(medians)} median rows to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
