"""Builds the test sample from the full raw files: tests/fixtures/raw/fhvhv_tripdata_YYYY-MM.parquet.

Per raw month: a fixed number of trips per company plus, on purpose, a few trips of every edge case
that exists in that file, plus a few trips of other license codes. Rows are chosen by a hash of the
trip, so re-running gives the same sample. Each sample file keeps its own month's schema (columns and
types differ between years). Every threshold comes from config/settings.yaml.
Run from the repo root:  .venv/bin/python -m tests.fixtures.make_sample
"""
import json
import os
import shutil

import duckdb

from src import settings

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(HERE, "raw")
SAMPLE = {"per_company": 2000, "per_edge": 5, "per_other": 50,  # sample size, not a definition
          "price_cells": 5, "per_price_cell": 60}  # busiest same-trip cells, so price tests are not empty
KEY = ("hash(request_datetime, on_scene_datetime, pickup_datetime, dropoff_datetime, PULocationID, "
       "DOLocationID, trip_miles, base_passenger_fare, driver_pay)")


def edges(cfg):
    """Edge cases the definitions in docs/prepare.md must handle; each is sampled per company."""
    m, z = cfg["metrics"], cfg["zones"]
    ids = lambda xs: ", ".join(str(int(x)) for x in xs)
    wait = "date_diff('microsecond', request_datetime, on_scene_datetime) / 1e6"
    pick = "date_diff('microsecond', request_datetime, pickup_datetime) / 1e6"
    return [
        "base_passenger_fare < 0",
        "driver_pay < 0",
        "trip_miles <= 0 OR trip_miles IS NULL",
        "on_scene_datetime IS NULL",
        "on_scene_datetime < request_datetime",
        "pickup_datetime < request_datetime",
        f"{wait} > {m['max_time_s']}",
        f"{pick} > {m['max_time_s']}",
        f"{wait} > {m['long_wait_s']} AND {wait} <= {m['max_time_s']}",
        f"access_a_ride_flag = '{m['access_a_ride_yes']}'",
        f"PULocationID IN ({ids(z['unknown_ids'])})",
        f"PULocationID IN ({ids(z['airports'])})",
        "strftime(request_datetime, '%Y-%m') <> $month",
        "driver_pay > base_passenger_fare AND base_passenger_fare >= 0",
    ]


def pick(where, limit):
    return (f"SELECT _h FROM t WHERE {where} "
            f"QUALIFY row_number() OVER (PARTITION BY hvfhs_license_num ORDER BY _h) <= {limit}")


def price_cells(cfg, ours):
    """Trips of the busiest same-trip cells (both companies), so matched prices and price bands exist."""
    p = cfg["prices"]
    cell = (f"PULocationID, DOLocationID, hour(request_datetime), isodow(request_datetime), "
            f"floor(trip_miles / {p['distance_bin_miles']})")
    a, b = (code for code, name in cfg["companies"].items() if name in p["pair"])
    busy = (f"SELECT {cell} FROM t WHERE {ours} AND trip_miles > 0 GROUP BY ALL "
            f"ORDER BY least(count(*) FILTER (WHERE hvfhs_license_num = '{a}'), "
            f"count(*) FILTER (WHERE hvfhs_license_num = '{b}')) DESC, 1, 2, 3, 4, 5 "
            f"LIMIT {SAMPLE['price_cells']}")
    return (f"SELECT _h FROM t WHERE {ours} AND trip_miles > 0 AND ({cell}) IN ({busy}) "
            f"QUALIFY row_number() OVER (PARTITION BY hvfhs_license_num, {cell} ORDER BY _h) <= "
            f"{SAMPLE['per_price_cell']}")


def sample_month(con, cfg, src, dst, month):
    companies = ", ".join(f"'{code}'" for code in cfg["companies"])
    ours = f"hvfhs_license_num IN ({companies})"
    con.execute(f"CREATE OR REPLACE TEMP VIEW t AS SELECT *, {KEY} AS _h FROM read_parquet('{src}')")
    picks = [pick(ours, SAMPLE["per_company"]), pick(f"NOT ({ours})", SAMPLE["per_other"])]
    picks += [pick(f"{ours} AND ({cond})", SAMPLE["per_edge"]) for cond in edges(cfg)]
    picks.append(price_cells(cfg, ours))
    union = " UNION ".join(f"({p})" for p in picks)
    con.execute(f"COPY (SELECT * EXCLUDE (_h) FROM t WHERE _h IN ({union}) ORDER BY _h) "
                f"TO '{dst}' (FORMAT parquet)", {"month": month})


def main():
    cfg = settings.load()
    raw = os.path.join(ROOT, cfg["download"]["raw_dir"])
    os.makedirs(OUT, exist_ok=True)
    con = duckdb.connect()
    prefix, suffix = "fhvhv_tripdata_", ".parquet"
    for name in sorted(os.listdir(raw)):
        if not (name.startswith(prefix) and name.endswith(suffix)):
            continue
        dst = os.path.join(OUT, name)
        sample_month(con, cfg, os.path.join(raw, name), dst, name[len(prefix):-len(suffix)])
        with open(os.path.join(raw, name + ".meta.json"), encoding="utf-8") as fh:
            meta = json.load(fh)
        meta["size"] = os.path.getsize(dst)
        with open(dst + ".meta.json", "w", encoding="utf-8") as fh:
            json.dump(meta, fh)
        print(name, con.sql(f"SELECT count(*) FROM '{dst}'").fetchone()[0], "rows")
    for url in (cfg["source"]["zone_lookup_url"], cfg["source"]["zone_shapes_url"]):
        name = url.rsplit("/", 1)[-1]
        shutil.copyfile(os.path.join(raw, name), os.path.join(OUT, name))


if __name__ == "__main__":
    main()
