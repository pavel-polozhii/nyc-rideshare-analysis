"""Independent recount of every number in docs/prepare.md, straight from raw trip rows.

Written by the test author from the contract, not from the code under test: tests and checks/full.py
compare the code's tables with these numbers. One row per trip in view `o`; the reason columns hold the
first matching exclusion reason (NULL = the trip counts in that measure).
"""
import csv
import glob
import os

import duckdb

METRICS = ["trips", "wait_n", "wait_sum_s", "wait_over_10m", "pickup_n", "pickup_sum_s",
           "pickup_over_10m", "money_n", "fare_sum", "driver_pay_sum", "tips_sum", "trips_with_tip",
           "miles_sum"]
COUNTS = {"trips", "wait_n", "wait_over_10m", "pickup_n", "pickup_over_10m", "money_n", "trips_with_tip"}
REASONS = {
    "wait": ["wait_not_comparable", "wait_no_on_scene", "wait_epoch_on_scene", "wait_access_a_ride",
             "wait_before_request", "wait_over_max"],
    "pickup": ["pickup_no_pickup", "pickup_access_a_ride", "pickup_before_request", "pickup_over_max"],
    "money": ["money_null", "money_negative_fare", "money_negative_pay", "money_no_miles"],
}
FLAGS = ["driver_pay_over_fare", "pickup_before_request", "request_other_month", "zone_unknown"]
PREFIX, SUFFIX = "fhvhv_tripdata_", ".parquet"


def zone_areas(lookup_csv, cfg):
    """zone_id -> area, by the contract's rule, from the lookup file."""
    z = cfg["zones"]
    airports = {int(k) for k in z["airports"]}
    unknown = {int(k) for k in z["unknown_ids"]}
    out = {}
    with open(lookup_csv, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            zid = int(row["LocationID"])
            if zid in airports:
                out[zid] = z["area_airports"]
            elif zid in unknown:
                out[zid] = z["area_unknown"]
            else:
                out[zid] = z["area_by_borough"][row["Borough"]]
    return out


def connect(raw_dir, cfg):
    """A DuckDB connection with view `o`: one row per trip of every trip file in raw_dir."""
    con = duckdb.connect()
    areas = zone_areas(os.path.join(raw_dir, "taxi_zone_lookup.csv"), cfg)
    con.execute("CREATE TABLE zone_area(zone_id INTEGER, area VARCHAR)")
    con.executemany("INSERT INTO zone_area VALUES (?, ?)", sorted(areas.items()))
    con.execute("CREATE TABLE company(code VARCHAR, name VARCHAR)")
    con.executemany("INSERT INTO company VALUES (?, ?)", list(cfg["companies"].items()))
    con.execute("CREATE TABLE wait_from(name VARCHAR, first_month VARCHAR)")
    con.executemany("INSERT INTO wait_from VALUES (?, ?)", list(cfg["metrics"]["wait_from"].items()))
    m = cfg["metrics"]
    weekend = ", ".join(str(int(d)) for d in cfg["calendar"]["weekend_dows"])
    unknown = ", ".join(str(int(d)) for d in cfg["zones"]["unknown_ids"])
    files = sorted(glob.glob(os.path.join(raw_dir, PREFIX + "*" + SUFFIX)))
    parts = []
    for f in files:
        month = os.path.basename(f)[len(PREFIX):-len(SUFFIX)]
        parts.append(f"""SELECT '{month}' AS file_month, hvfhs_license_num AS code, request_datetime AS rq,
            on_scene_datetime AS os, pickup_datetime AS pu, CAST(PULocationID AS INTEGER) AS zone_id,
            base_passenger_fare AS fare, driver_pay AS pay, tips, trip_miles AS miles,
            access_a_ride_flag AS aar, CAST(DOLocationID AS INTEGER) AS dz,
            shared_request_flag AS shared FROM read_parquet('{f}')""")
    con.execute("CREATE VIEW r AS " + " UNION ALL ".join(parts))  # a view: the full data does not fit in memory
    yes = m["access_a_ride_yes"]
    con.execute(f"""CREATE VIEW o AS
    WITH b AS (
      SELECT r.*, c.name AS company, a.area,
        hour(rq) AS hour, isodow(rq) AS dow,
        CASE WHEN isodow(rq) IN ({weekend}) THEN 'weekend' ELSE 'weekday' END AS day_type,
        date_diff('microsecond', rq, os) / 1e6 AS w, date_diff('microsecond', rq, pu) / 1e6 AS p,
        coalesce(aar = '{yes}', false) AS is_aar,
        wf.first_month AS wfrom
      FROM r LEFT JOIN company c ON r.code = c.code LEFT JOIN zone_area a ON r.zone_id = a.zone_id
      LEFT JOIN wait_from wf ON wf.name = c.name)
    SELECT *,
      CASE WHEN wfrom IS NOT NULL AND file_month < wfrom THEN 'wait_not_comparable'
           WHEN os IS NULL THEN 'wait_no_on_scene'
           WHEN year(os) = {int(m['epoch_placeholder_year'])} THEN 'wait_epoch_on_scene'
           WHEN is_aar THEN 'wait_access_a_ride'
           WHEN os < rq THEN 'wait_before_request'
           WHEN w > {m['max_time_s']} THEN 'wait_over_max' END AS wait_reason,
      CASE WHEN pu IS NULL THEN 'pickup_no_pickup'
           WHEN is_aar THEN 'pickup_access_a_ride'
           WHEN pu < rq THEN 'pickup_before_request'
           WHEN p > {m['max_time_s']} THEN 'pickup_over_max' END AS pickup_reason,
      CASE WHEN fare IS NULL OR pay IS NULL OR tips IS NULL THEN 'money_null'
           WHEN fare < 0 THEN 'money_negative_fare'
           WHEN pay < 0 THEN 'money_negative_pay'
           WHEN miles IS NULL OR miles <= 0 THEN 'money_no_miles' END AS money_reason,
      coalesce(fare >= 0 AND pay >= 0 AND miles > 0 AND tips IS NOT NULL AND pay > fare, false)
        AS driver_pay_over_fare,
      coalesce(pu < rq, false) AS pickup_before_request,
      strftime(rq, '%Y-%m') <> file_month AS request_other_month,
      zone_id IN ({unknown}) AS zone_unknown
    FROM b""")
    return con


def _exprs(cfg):
    long_s = cfg["metrics"]["long_wait_s"]
    return f"""count(*) AS trips,
        count(*) FILTER (wait_reason IS NULL) AS wait_n,
        coalesce(sum(w) FILTER (wait_reason IS NULL), 0) AS wait_sum_s,
        count(*) FILTER (wait_reason IS NULL AND w > {long_s}) AS wait_over_10m,
        count(*) FILTER (pickup_reason IS NULL) AS pickup_n,
        coalesce(sum(p) FILTER (pickup_reason IS NULL), 0) AS pickup_sum_s,
        count(*) FILTER (pickup_reason IS NULL AND p > {long_s}) AS pickup_over_10m,
        count(*) FILTER (money_reason IS NULL) AS money_n,
        coalesce(sum(fare) FILTER (money_reason IS NULL), 0) AS fare_sum,
        coalesce(sum(pay) FILTER (money_reason IS NULL), 0) AS driver_pay_sum,
        coalesce(sum(tips) FILTER (money_reason IS NULL), 0) AS tips_sum,
        count(*) FILTER (money_reason IS NULL AND tips > 0) AS trips_with_tip,
        coalesce(sum(miles) FILTER (money_reason IS NULL), 0) AS miles_sum"""


def metrics(con, cfg, where="TRUE"):
    """The 13 metrics over the company trips matching `where` (SQL over view o)."""
    row = con.sql(f"SELECT {_exprs(cfg)} FROM o WHERE company IS NOT NULL AND ({where})").fetchone()
    return dict(zip(METRICS, row))


def grouped(con, cfg, keys, where="TRUE"):
    """DataFrame: the 13 metrics per group of `keys` (SQL expressions with aliases, over view o)."""
    cols = ", ".join(keys)
    return con.sql(f"SELECT {cols}, {_exprs(cfg)} FROM o WHERE company IS NOT NULL AND ({where}) "
                   f"GROUP BY ALL").df()


def log_counts(con):
    """{(month, company, kind, reason): rows} for every cleaning-log row the contract requires."""
    out = {}
    for month, n in con.sql("SELECT file_month, count(*) FROM o GROUP BY 1").fetchall():
        out[(month, "all", "in", "all")] = n
    for month, code, n in con.sql(
            "SELECT file_month, code, count(*) FROM o WHERE company IS NULL GROUP BY 1, 2").fetchall():
        out[(month, code, "dropped", "other_company")] = n
    pairs = con.sql("SELECT DISTINCT file_month, company FROM o WHERE company IS NOT NULL").fetchall()
    for month, company in pairs:
        where = f"file_month = '{month}' AND company = '{company}'"
        out[(month, company, "kept", "all")] = con.sql(f"SELECT count(*) FROM o WHERE {where}").fetchone()[0]
        for measure, reasons in REASONS.items():
            for reason in reasons:
                out[(month, company, "excluded", reason)] = con.sql(
                    f"SELECT count(*) FROM o WHERE {where} AND {measure}_reason = '{reason}'").fetchone()[0]
        for flag in FLAGS:
            out[(month, company, "flag", flag)] = con.sql(
                f"SELECT count(*) FROM o WHERE {where} AND {flag}").fetchone()[0]
    return out


def _band_case(column, edges, labels):
    parts = [f"WHEN {column} >= {lo} THEN '{lab}'" for lo, lab in reversed(list(zip(edges, labels)))]
    return "CASE " + " ".join(parts) + " END"


def band_labels(cfg):
    """(distance labels, hour labels) as the contract names them."""
    d, h = cfg["prices"]["distance_bands"], cfg["prices"]["hour_bands"]
    dist = [f"{lo}-{hi}" for lo, hi in zip(d, d[1:])] + [f"{d[-1]}+"]
    hours = [f"{lo:02d}-{hi - 1:02d}" for lo, hi in zip(h, h[1:])] + [f"{h[-1]:02d}-23"]
    return dist, hours


def _eligible(cfg):
    p = cfg["prices"]
    return (f"money_reason IS NULL AND coalesce(shared, '') <> '{p['shared_yes']}' "
            f"AND company IN ('{p['pair'][0]}', '{p['pair'][1]}')")


def price_match(con, cfg):
    """DataFrame: the contract's price_match per month x area x dist_band x hour_band x day_type."""
    p = cfg["prices"]
    a, b = p["pair"]
    la, lb = a.lower(), b.lower()
    dist, hours = band_labels(cfg)
    width = p["distance_bin_miles"]
    need = p["min_trips_each"]
    return con.sql(f"""
      WITH e AS (SELECT * FROM o WHERE {_eligible(cfg)}),
      c AS (SELECT file_month, zone_id, dz, hour, day_type, floor(miles / {width}) AS bin,
              count(*) FILTER (company = '{a}') AS an, sum(fare) FILTER (company = '{a}') AS af,
              sum(pay) FILTER (company = '{a}') AS ap,
              count(*) FILTER (company = '{b}') AS bn, sum(fare) FILTER (company = '{b}') AS bf,
              sum(pay) FILTER (company = '{b}') AS bp
            FROM e GROUP BY ALL HAVING an >= {need} AND bn >= {need})
      SELECT c.file_month AS month, za.area,
             {_band_case(f"c.bin * {width}", p["distance_bands"], dist)} AS dist_band,
             {_band_case("c.hour", p["hour_bands"], hours)} AS hour_band, c.day_type,
             sum(an) AS {la}_n, sum(af) AS {la}_fare_sum, sum(an * bf / bn) AS {lb}_fare_at_{la}_mix_sum,
             sum(ap) AS {la}_pay_sum, sum(an * bp / bn) AS {lb}_pay_at_{la}_mix_sum
      FROM c JOIN zone_area za ON za.zone_id = c.zone_id GROUP BY ALL""").df()


def wait_by_price(con, cfg):
    """DataFrame: the contract's wait_by_price per company x area x month x hour x day_type x price_band."""
    p = cfg["prices"]
    width = p["distance_bin_miles"]
    long_s = cfg["metrics"]["long_wait_s"]
    return con.sql(f"""
      WITH e AS (SELECT o.*, ({_eligible(cfg)}) AS ok FROM o WHERE company IS NOT NULL),
      m AS (SELECT *,
              quantile_cont(fare, 0.5) OVER cell AS med, count(*) OVER cell AS cn
            FROM e WHERE ok
            WINDOW cell AS (PARTITION BY company, file_month, zone_id, dz, hour, day_type, floor(miles / {width}))),
      banded AS (
        SELECT company, area, file_month, hour, day_type, wait_reason, w,
          CASE WHEN cn >= {p['band_cell_min_trips']} AND med > 0 THEN
                 CASE WHEN fare / med < {p['low_below']} THEN 'low'
                      WHEN fare / med >= {p['high_from']} THEN 'high' ELSE 'normal' END
               ELSE 'unbanded' END AS price_band
        FROM m
        UNION ALL
        SELECT company, area, file_month, hour, day_type, wait_reason, w, 'unbanded' FROM e WHERE NOT ok)
      SELECT company, area, file_month AS month, hour, day_type, price_band,
             count(*) FILTER (wait_reason IS NULL) AS wait_n,
             count(*) FILTER (wait_reason IS NULL AND w > {long_s}) AS wait_over_10m
      FROM banded GROUP BY ALL""").df()
