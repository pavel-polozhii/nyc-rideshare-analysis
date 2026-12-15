"""INVENTED rows for the exclusion reasons that never occur in the real Uber and Lyft data
(docs/data-notes.md): on-scene time in 1970, null fare / pay / tips, null pickup time.

Takes eight real sample rows of 2026-09 and breaks four of them by hand. The result is NOT real data
and is used only by the tests of those reasons: tests/fixtures/invented/fhvhv_tripdata_2026-09.parquet.
Run from the repo root:  .venv/bin/python -m tests.fixtures.make_invented
"""
import json
import os
import shutil

import duckdb

from src import settings

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "raw")
OUT = os.path.join(HERE, "invented")
NAME = "fhvhv_tripdata_2026-09.parquet"

# (row number in the picked rows, column, new value) — every change is invented.
BREAKS = [
    (1, "on_scene_datetime", "TIMESTAMP '1970-01-01 00:00:00'"),
    (2, "base_passenger_fare", "NULL"),
    (5, "pickup_datetime", "NULL"),
    (6, "tips", "NULL"),
]


def main():
    cfg = settings.load()
    uber, lyft = list(cfg["companies"])
    os.makedirs(OUT, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"""CREATE TABLE t AS
        (SELECT * FROM read_parquet('{os.path.join(SRC, NAME)}') WHERE hvfhs_license_num = '{uber}'
         AND on_scene_datetime >= request_datetime AND pickup_datetime >= on_scene_datetime
         AND base_passenger_fare > 0 AND driver_pay > 0 AND trip_miles > 0 ORDER BY request_datetime LIMIT 4)
        UNION ALL
        (SELECT * FROM read_parquet('{os.path.join(SRC, NAME)}') WHERE hvfhs_license_num = '{lyft}'
         AND on_scene_datetime >= request_datetime AND pickup_datetime >= on_scene_datetime
         AND base_passenger_fare > 0 AND driver_pay > 0 AND trip_miles > 0 ORDER BY request_datetime LIMIT 4)""")
    con.execute("CREATE TABLE n AS SELECT row_number() OVER (ORDER BY hvfhs_license_num DESC, request_datetime) AS rn, * FROM t")
    for rn, column, value in BREAKS:
        con.execute(f"UPDATE n SET {column} = {value} WHERE rn = {rn}")
    dst = os.path.join(OUT, NAME)
    con.execute(f"COPY (SELECT * EXCLUDE (rn) FROM n ORDER BY rn) TO '{dst}' (FORMAT parquet)")
    with open(os.path.join(SRC, NAME + ".meta.json"), encoding="utf-8") as fh:
        meta = json.load(fh)
    meta["size"] = os.path.getsize(dst)
    with open(dst + ".meta.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh)
    lookup = cfg["source"]["zone_lookup_url"].rsplit("/", 1)[-1]
    shutil.copyfile(os.path.join(SRC, lookup), os.path.join(OUT, lookup))
    print(con.sql("SELECT rn, hvfhs_license_num, on_scene_datetime, pickup_datetime, base_passenger_fare, tips FROM n ORDER BY rn").fetchall())


if __name__ == "__main__":
    main()
