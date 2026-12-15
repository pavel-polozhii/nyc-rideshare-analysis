"""Contract tests for the README medians (docs/analysis.md), written before the code.

Expected numbers come from tests/oracle.py's independent per-trip view `o` and Python's exact median,
never from the code under test.
"""
import csv
import datetime as dt
import math
import os
import shutil
import statistics
import subprocess
import sys

import duckdb
import pytest

from src import settings
from tests import oracle

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SAMPLE = os.path.join(HERE, "fixtures", "raw")
COLUMNS = ["measure", "company", "month", "slice_kind", "slice", "n", "median_s"]


def run(raw_dir, out_dir):
    return subprocess.run([sys.executable, "-m", "src.analysis", "--raw-dir", str(raw_dir),
                           "--out", str(out_dir)], cwd=REPO, capture_output=True, text=True)


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.reader(fh))


def half_up(x):
    return int(math.floor(x + 0.5))


def recount(raw_dir, cfg):
    """{(measure, company, month, slice_kind, slice): (n, median_s)} from raw rows."""
    con = oracle.connect(str(raw_dir), cfg)
    out = {}
    slices = [("all", "'All'", "TRUE"), ("area", "area", "area IS NOT NULL")]
    for b in cfg["analysis"]["time_bands"]:
        lo, hi = b["hours"]
        label = b["label"].replace("'", "''")
        slices.append(("time_band", f"'{label}'",
                       f"day_type = '{b['day_type']}' AND hour BETWEEN {int(lo)} AND {int(hi)}"))
    for measure, col in (("wait", "w"), ("pickup", "p")):
        for kind, sl, where in slices:
            rows = con.execute(f"""SELECT company, file_month, {sl} AS s, list({col}) FROM o
                WHERE {measure}_reason IS NULL AND company IS NOT NULL AND {where}
                GROUP BY ALL""").fetchall()
            for company, month, s, values in rows:
                out[(measure, company, month, kind, s)] = (len(values), half_up(statistics.median(values)))
    return out


@pytest.fixture(scope="module")
def cfg():
    return settings.load()


@pytest.fixture(scope="module")
def sample_out(tmp_path_factory):
    out = tmp_path_factory.mktemp("analysis") / "nested" / "out"   # a missing folder: must be created
    res = run(SAMPLE, out)
    assert res.returncode == 0, res.stderr
    return out


def test_columns_and_types(sample_out):
    rows = read_csv(sample_out / "medians.csv")
    assert rows[0] == COLUMNS
    assert len(rows) > 1
    for r in rows[1:]:
        assert len(r) == len(COLUMNS)
        assert r[5].isdigit() and r[6].isdigit(), r


def test_sorted_and_unique(sample_out):
    body = read_csv(sample_out / "medians.csv")[1:]
    keys = [tuple(r[:5]) for r in body]
    assert keys == sorted(keys)
    assert len(keys) == len(set(keys))


def test_equals_recount(sample_out, cfg):
    got = {tuple(r[:5]): (int(r[5]), int(r[6])) for r in read_csv(sample_out / "medians.csv")[1:]}
    exp = recount(SAMPLE, cfg)
    assert set(got) - set(exp) == set(), "rows the recount does not have"
    assert set(exp) - set(got) == set(), "rows missing"
    diff = {k: (got[k], exp[k]) for k in exp if got[k] != exp[k]}
    assert diff == {}


def test_lyft_wait_only_from_wait_from(sample_out, cfg):
    first = cfg["metrics"]["wait_from"]["Lyft"]
    body = read_csv(sample_out / "medians.csv")[1:]
    assert not [r for r in body if r[0] == "wait" and r[1] == "Lyft" and r[2] < first]
    assert [r for r in body if r[0] == "pickup" and r[1] == "Lyft" and r[2] < first]


def test_slice_names(sample_out, cfg):
    body = read_csv(sample_out / "medians.csv")[1:]
    labels = {b["label"] for b in cfg["analysis"]["time_bands"]}
    z = cfg["zones"]
    areas = set(z["area_by_borough"].values()) | {z["area_airports"], z["area_unknown"]}
    assert {r[4] for r in body if r[3] == "time_band"} <= labels
    assert {r[4] for r in body if r[3] == "area"} <= areas
    assert {r[4] for r in body if r[3] == "all"} == {"All"}


def test_meta(sample_out, cfg):
    rows = read_csv(sample_out / "meta.csv")
    assert rows[0] == ["key", "value"]
    meta = dict(rows[1:])
    assert set(meta) == {"run_date", "period_start", "period_end", "months"}
    files = sorted(f for f in os.listdir(SAMPLE)
                   if f.startswith(oracle.PREFIX) and f.endswith(oracle.SUFFIX))
    months = [f[len(oracle.PREFIX):-len(oracle.SUFFIX)] for f in files]
    window = months[-cfg["period"]["window_months"]:]
    assert meta["months"] == str(len(months))
    assert meta["period_start"] == window[0] and meta["period_end"] == window[-1]
    run_date = dt.date.fromisoformat(meta["run_date"])
    assert abs((run_date - dt.datetime.now(dt.timezone.utc).date()).days) <= 1


def test_rerun_overwrites(sample_out):
    res = run(SAMPLE, sample_out)
    assert res.returncode == 0, res.stderr
    assert read_csv(sample_out / "medians.csv")[0] == COLUMNS


def test_missing_folder(tmp_path):
    missing = tmp_path / "nope"
    res = run(missing, tmp_path / "out")
    assert res.returncode == 1
    assert str(missing) in res.stdout + res.stderr


def test_no_trip_files(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    shutil.copy(os.path.join(SAMPLE, "taxi_zone_lookup.csv"), raw)
    res = run(raw, tmp_path / "out")
    assert res.returncode == 1
    assert str(raw) in res.stdout + res.stderr


def test_no_zone_lookup(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    name = sorted(f for f in os.listdir(SAMPLE) if f.endswith(oracle.SUFFIX))[0]
    shutil.copy(os.path.join(SAMPLE, name), raw)
    res = run(raw, tmp_path / "out")
    assert res.returncode == 1
    assert str(raw) in res.stdout + res.stderr


def _write_month(raw, month, code, trips):
    """trips: (request, on_scene_after_s, pickup_after_s); zone 161 (Manhattan), no access-a-ride."""
    con = duckdb.connect()
    values = ", ".join(
        f"('{code}', TIMESTAMP '{rq}', TIMESTAMP '{rq}' + INTERVAL {w} SECOND, "
        f"TIMESTAMP '{rq}' + INTERVAL {p} SECOND, 161, 161, 20.0, 15.0, 0.0, 2.0, 'N', 'N')"
        for rq, w, p in trips)
    con.execute(f"""COPY (SELECT * FROM (VALUES {values}) t(hvfhs_license_num, request_datetime,
        on_scene_datetime, pickup_datetime, PULocationID, DOLocationID, base_passenger_fare, driver_pay,
        tips, trip_miles, access_a_ride_flag, shared_request_flag))
        TO '{raw}/{oracle.PREFIX}{month}{oracle.SUFFIX}' (FORMAT PARQUET)""")


def test_invented_half_case_and_bands(tmp_path, cfg):
    codes = {v: k for k, v in cfg["companies"].items()}
    raw = tmp_path / "raw"
    raw.mkdir()
    shutil.copy(os.path.join(SAMPLE, "taxi_zone_lookup.csv"), raw)
    # Tuesday 2025-10-07: two trips in "Weekday 7-9am", one at 10:00 outside every band.
    _write_month(raw, "2025-10", codes["Uber"], [("2025-10-07 08:00:00", 100, 200),
                                                  ("2025-10-07 09:59:00", 101, 202),
                                                  ("2025-10-07 10:00:00", 50, 300)])
    # Lyft before its wait_from month: pickup rows only.
    _write_month(raw, "2025-07", codes["Lyft"], [("2025-07-08 12:00:00", 100, 200),
                                                  ("2025-07-08 12:30:00", 100, 202)])
    out = tmp_path / "out"
    res = run(raw, out)
    assert res.returncode == 0, res.stderr
    got = {tuple(r[:5]): (int(r[5]), int(r[6])) for r in read_csv(out / "medians.csv")[1:]}
    assert got[("wait", "Uber", "2025-10", "time_band", "Weekday 7-9am")] == (2, 101)   # 100.5 -> 101
    assert got[("pickup", "Uber", "2025-10", "time_band", "Weekday 7-9am")] == (2, 201)
    assert got[("wait", "Uber", "2025-10", "all", "All")] == (3, 100)
    assert got[("pickup", "Uber", "2025-10", "all", "All")] == (3, 202)
    assert got[("pickup", "Lyft", "2025-07", "all", "All")] == (2, 201)
    assert not [k for k in got if k[0] == "wait" and k[1] == "Lyft"]
    assert len(got) == 8   # Uber wait 3 + Uber pickup 3 (all, area, band) + Lyft pickup 2 (all, area)
    assert got == recount(raw, cfg)
    meta = dict(read_csv(out / "meta.csv")[1:])
    assert (meta["months"], meta["period_start"], meta["period_end"]) == ("2", "2025-07", "2025-10")
