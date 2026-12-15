"""Full-data check: the code's tables against an independent recount on all raw files.

Runs locally after `python -m src.prepare` and `python -m src.build` (raw/ is not in git, so this is
not part of pytest). Prints a report and exits 1 on any mismatch. The report is committed as
checks/full-report.txt.  Run from the repo root:  .venv/bin/python -m checks.full
"""
import json
import math
import os
import sys

import duckdb
import pandas as pd

from src import settings
from tests import oracle

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REL = 1e-9
PREFIX, SUFFIX = "fhvhv_tripdata_", ".parquet"
TEXT = {"company": str, "area": str, "month": str, "day_type": str, "period": str}

# The eight slices: label, recount filter, table, table filter.
SLICES = [
    ("all", "TRUE", "by_area", lambda d: d),
    ("Uber", "company='Uber'", "by_area", lambda d: d[d.company == "Uber"]),
    ("Lyft", "company='Lyft'", "by_area", lambda d: d[d.company == "Lyft"]),
    ("airports, weekdays, 7-9, Uber",
     "company='Uber' AND area='Airports' AND day_type='weekday' AND hour IN (7, 8)", "by_area",
     lambda d: d[(d.company == "Uber") & (d.area == "Airports") & (d.day_type == "weekday") & d.hour.isin([7, 8])]),
    ("Manhattan, weekend, Lyft", "company='Lyft' AND area='Manhattan' AND day_type='weekend'", "by_area",
     lambda d: d[(d.company == "Lyft") & (d.area == "Manhattan") & (d.day_type == "weekend")]),
    ("Brooklyn, 17-19", "area='Brooklyn' AND hour IN (17, 18)", "by_area",
     lambda d: d[(d.area == "Brooklyn") & d.hour.isin([17, 18])]),
    ("one month (newest)", None, "by_area", None),
    ("zone 132 (JFK) on the map", "zone_id = 132", "by_zone", lambda d: d[d.zone_id == 132]),
]


def same(a, b, name):
    if name in oracle.COUNTS:
        return int(a) == int(b)
    return math.isclose(float(a), float(b), rel_tol=REL, abs_tol=1e-6)


def main():
    cfg = settings.load()
    raw = os.path.join(ROOT, cfg["download"]["raw_dir"])
    monthly = os.path.join(ROOT, cfg["prepare"]["monthly_dir"])
    sheets = os.path.join(ROOT, cfg["prepare"]["sheets_dir"])
    lines, bad = [], 0

    def report(ok, text):
        nonlocal bad
        bad += 0 if ok else 1
        lines.append(("ok   " if ok else "FAIL ") + text)

    con = duckdb.connect()
    months = sorted(n[len(PREFIX):-len(SUFFIX)] for n in os.listdir(raw) if n.startswith(PREFIX) and n.endswith(SUFFIX))
    for m in months:
        name = PREFIX + m + SUFFIX
        rows = dict(con.sql(f"SELECT hvfhs_license_num, count(*) FROM '{os.path.join(raw, name)}' GROUP BY 1").fetchall())
        area = pd.read_csv(os.path.join(monthly, m, "by_area.csv"), dtype=TEXT)
        for code, company in cfg["companies"].items():
            got = int(area[area.company == company]["trips"].sum())
            report(got == rows.get(code, 0), f"{m} {company}: trips {got} = rows in file {rows.get(code, 0)}")
        with open(os.path.join(raw, name + ".meta.json"), encoding="utf-8") as fh:
            side = json.load(fh)
        with open(os.path.join(monthly, m, "source.json"), encoding="utf-8") as fh:
            src = json.load(fh)
        report(src.get("last_modified") == side["last_modified"],
               f"{m} source date {src.get('last_modified')} = download {side['last_modified']}")

    tables = {n: pd.read_csv(os.path.join(sheets, f"{n}.csv"), dtype=TEXT) for n in ("by_area", "by_zone")}
    tables["by_area"] = tables["by_area"][tables["by_area"]["period"] == "window"]  # the year-ago month is extra
    window = sorted(tables["by_area"]["month"].unique())
    ora = oracle.connect(raw, cfg)
    in_window = "file_month IN (" + ", ".join(f"'{m}'" for m in window) + ")"
    for label, where, table, pick in SLICES:
        if where is None:
            where, pick = f"file_month = '{window[-1]}'", (lambda d: d[d.month == window[-1]])
            label = f"one month ({window[-1]})"
        want = oracle.metrics(ora, cfg, f"{in_window} AND {where}")
        got_df = pick(tables[table])
        for k in oracle.METRICS:
            got = got_df[k].sum() if len(got_df) else 0
            report(same(got, want[k], k), f"{label}: {k} {got} = recount {want[k]}")

    text = "\n".join(lines) + f"\n\n{'GREEN' if bad == 0 else 'RED'}: {bad} mismatches\n"
    print(text)
    with open(os.path.join(ROOT, "checks", "full-report.txt"), "w", encoding="utf-8") as fh:
        fh.write(text)
    sys.exit(0 if bad == 0 else 1)


if __name__ == "__main__":
    main()
