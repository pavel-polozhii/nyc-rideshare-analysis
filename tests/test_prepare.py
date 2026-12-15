"""Contract tests for docs/prepare.md (src/prepare.py, src/build.py).

Every expected number comes from tests/oracle.py — an independent recount from raw rows — never from
the code under test. Sample: tests/fixtures/raw (real rows, see make_sample.py); reasons that never occur
in real data: tests/fixtures/invented (invented rows, see make_invented.py).
"""
import datetime as dt
import json
import math
import os
import re
import shutil

import pandas as pd
import pytest

from src import build as build_mod
from src import prepare, settings
from tests import oracle

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = os.path.join(HERE, "fixtures", "raw")
INVENTED = os.path.join(HERE, "fixtures", "invented")
NOW = dt.datetime(2026, 11, 10, 12, 0, 0, tzinfo=dt.timezone.utc)
RUN_ID = "test-run-1"
REL = 1e-9

# Literal expectations for the sample (19 files: Septembers 2019-2025 and 2025-10 ... 2026-09).
MONTHS = ["2019-09", "2020-09", "2021-09", "2022-09", "2023-09", "2024-09", "2025-09", "2025-10",
          "2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06",
          "2026-07", "2026-08", "2026-09"]
WINDOW = MONTHS[7:]
YEAR_AGO = "2025-09"
SHEET_MONTHS = [YEAR_AGO] + WINDOW
TREND_YEARS = [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026]
PRICE_COLS = ["lyft_n", "lyft_fare_sum", "uber_fare_at_lyft_mix_sum", "lyft_pay_sum", "uber_pay_at_lyft_mix_sum"]
WAIT_COLS = ["wait_n", "wait_over_10m"]
BAND_ORDER = ["low", "normal", "high", "unbanded"]
MONTHLY_GRAIN = {
    "by_area": ["company", "area", "month", "hour", "dow", "day_type"],
    "by_zone": ["company", "zone_id", "hour", "day_type"],
    "price_match": ["month", "area", "dist_band", "hour_band", "day_type"],
    "wait_by_price": ["company", "area", "month", "hour", "day_type", "price_band"],
}
GRAIN = {
    "by_area": ["company", "area", "month", "period", "hour", "dow", "day_type"],
    "by_zone": ["company", "zone_id", "hour", "day_type"],
    "trend": ["company", "area", "year"],
    "price_match": ["month", "period", "area", "dist_band", "hour_band", "day_type"],
    "wait_by_price": ["company", "area", "month", "period", "hour", "day_type", "price_band"],
}
MONTHLY_COLUMNS = {
    "by_area": MONTHLY_GRAIN["by_area"] + oracle.METRICS,
    "by_zone": MONTHLY_GRAIN["by_zone"] + oracle.METRICS,
    "price_match": MONTHLY_GRAIN["price_match"] + PRICE_COLS,
    "wait_by_price": MONTHLY_GRAIN["wait_by_price"] + WAIT_COLS,
    "cleaning_log": ["month", "company", "kind", "reason", "rows"],
}
COLUMNS = {
    "by_area": GRAIN["by_area"] + oracle.METRICS,
    "by_zone": GRAIN["by_zone"] + oracle.METRICS,
    "trend": GRAIN["trend"] + oracle.METRICS,
    "price_match": GRAIN["price_match"] + PRICE_COLS,
    "wait_by_price": GRAIN["wait_by_price"] + WAIT_COLS,
    "zones": ["zone_id", "zone", "borough", "area", "lon", "lat"],
    "cleaning_log": ["month", "company", "kind", "reason", "rows"],
    "meta": ["key", "value"],
}
TEXT = {"company": str, "area": str, "month": str, "day_type": str, "kind": str, "reason": str,
        "zone": str, "borough": str, "key": str, "value": str, "period": str, "dist_band": str,
        "hour_band": str, "price_band": str}


@pytest.fixture(scope="session")
def cfg():
    return settings.load()


@pytest.fixture(scope="session")
def ora(cfg):
    return oracle.connect(SAMPLE, cfg)


@pytest.fixture(scope="session")
def prepared(cfg, tmp_path_factory):
    out = tmp_path_factory.mktemp("monthly")
    months = prepare.prepare_all(cfg, raw_dir=SAMPLE, out_dir=str(out))
    return out, months


@pytest.fixture(scope="session")
def built(cfg, prepared):
    out, _ = prepared
    return build_mod.build(cfg, str(out), SAMPLE, RUN_ID, NOW)


@pytest.fixture(scope="session")
def tables(built, tmp_path_factory):
    """The sheet tables as they reach the sheet: written to CSV and read back."""
    out = tmp_path_factory.mktemp("sheets")
    build_mod.write_tables(built, str(out))
    return {name: read_csv(os.path.join(out, f"{name}.csv")) for name in built}


def read_csv(path):
    return pd.read_csv(path, dtype=TEXT, keep_default_na=False, float_precision="round_trip")


def close(a, b, name):
    if name in oracle.COUNTS or name in ("lyft_n", "wait_over_10m"):
        return int(a) == int(b)
    return math.isclose(float(a), float(b), rel_tol=REL, abs_tol=1e-6)


def assert_metrics(got, want, label):
    bad = {k: (got[k], want[k]) for k in oracle.METRICS if not close(got[k], want[k], k)}
    assert not bad, f"{label}: {bad}"


def sorted_by(df, grain):
    """Rows sorted by the grain: numbers numerically, text by code point, price bands in contract order."""
    keys = df[grain].copy()
    if "price_band" in keys:
        keys["price_band"] = keys["price_band"].map(BAND_ORDER.index)
    return keys.equals(keys.sort_values(grain).reset_index(drop=True))


def sum_metrics(df):
    return {k: (df[k].sum() if len(df) else 0) for k in oracle.METRICS}


def in_list(values):
    return ", ".join(f"'{v}'" for v in values)


# ---------- prepare: monthly outputs ----------

def test_prepare_all_returns_every_month_sorted(prepared):
    out, months = prepared
    assert months == MONTHS
    for m in MONTHS:
        for f in ("by_area.csv", "by_zone.csv", "price_match.csv", "wait_by_price.csv", "cleaning_log.csv",
                  "source.json"):
            assert os.path.isfile(os.path.join(out, m, f)), (m, f)


def test_source_json_from_sidecar(prepared):
    out, _ = prepared
    for m in MONTHS:
        name = f"fhvhv_tripdata_{m}.parquet"
        with open(os.path.join(SAMPLE, name + ".meta.json"), encoding="utf-8") as fh:
            side = json.load(fh)
        with open(os.path.join(out, m, "source.json"), encoding="utf-8") as fh:
            got = json.load(fh)
        assert got == {"file": name, "size": side["size"], "last_modified": side["last_modified"]}


def test_monthly_columns_exact(prepared):
    out, _ = prepared
    for m in MONTHS:
        for name, cols in MONTHLY_COLUMNS.items():
            assert list(read_csv(os.path.join(out, m, f"{name}.csv")).columns) == cols, (m, name)


def assert_frames(got, want, keys, label, values=None):
    """Same set of groups and the same values (default: the 13 metrics) in every group."""
    got = got.reset_index(drop=True)
    merged = got.merge(want, on=keys, how="outer", suffixes=("", "_want"), indicator=True)
    assert (merged["_merge"] == "both").all(), (label, merged[merged["_merge"] != "both"][keys].head(10))
    for k in values or oracle.METRICS:
        ok = [close(a, b, k) for a, b in zip(merged[k], merged[k + "_want"])]
        assert all(ok), (label, k, merged.loc[[not x for x in ok], keys + [k, k + "_want"]].head(5))


def test_monthly_by_area_equals_recount_cell_by_cell(prepared, ora, cfg):
    """Every (company, area, month, hour, dow) cell of every month equals the recount; no extra cells."""
    out, _ = prepared
    got = pd.concat([read_csv(os.path.join(out, m, "by_area.csv")) for m in MONTHS])
    assert (got["trips"] > 0).all(), "only non-empty groups are written"
    want = oracle.grouped(ora, cfg, ["company", "area", "file_month AS month", "hour", "dow"])
    assert_frames(got, want, ["company", "area", "month", "hour", "dow"], "monthly by_area")


def test_monthly_by_zone_totals_per_month(prepared, ora, cfg):
    out, _ = prepared
    for m in MONTHS:
        got = read_csv(os.path.join(out, m, "by_zone.csv"))
        for company in ("Uber", "Lyft"):
            want = oracle.metrics(ora, cfg, f"company='{company}' AND file_month='{m}'")
            assert_metrics(sum_metrics(got[got.company == company]), want, (m, company))


def test_day_type_hour_dow_consistent(prepared, cfg):
    out, _ = prepared
    weekend = set(int(d) for d in cfg["calendar"]["weekend_dows"])
    for m in MONTHS:
        df = read_csv(os.path.join(out, m, "by_area.csv"))
        assert df["hour"].between(0, 23).all() and df["dow"].between(1, 7).all()
        expect = df["dow"].map(lambda d: "weekend" if d in weekend else "weekday")
        assert (df["day_type"] == expect).all(), m


def test_trips_per_month_equal_rows_in_file(prepared, cfg):
    """Requests from neighbouring months stay in the file's month: trips = rows of the company in the file."""
    import duckdb
    out, _ = prepared
    con = duckdb.connect()
    for m in MONTHS:
        df = read_csv(os.path.join(out, m, "by_area.csv"))
        for code, company in cfg["companies"].items():
            rows = con.sql(f"SELECT count(*) FROM '{SAMPLE}/fhvhv_tripdata_{m}.parquet' "
                           f"WHERE hvfhs_license_num = '{code}'").fetchone()[0]
            assert int(df[df.company == company]["trips"].sum()) == rows, (m, company)
            assert (df["month"] == m).all()


def test_sample_has_requests_from_other_months(ora):
    n = ora.sql("SELECT count(*) FROM o WHERE company IS NOT NULL AND request_other_month").fetchone()[0]
    assert n > 0, "the sample must contain requests from a neighbouring month"


# ---------- cleaning log ----------

def monthly_logs(out):
    return pd.concat([read_csv(os.path.join(out, m, "cleaning_log.csv")) for m in MONTHS])


def test_cleaning_log_equals_recount_exactly(prepared, ora):
    out, _ = prepared
    got = {(r.month, r.company, r.kind, r.reason): int(r.rows) for r in monthly_logs(out).itertuples()}
    want = oracle.log_counts(ora)
    assert set(got) == set(want), {"missing": sorted(set(want) - set(got))[:10],
                                   "extra": sorted(set(got) - set(want))[:10]}
    diff = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
    assert not diff, diff


def test_cleaning_log_invariants(prepared):
    out, _ = prepared
    log = monthly_logs(out)
    measure_n = {"wait": "wait_n", "pickup": "pickup_n", "money": "money_n"}
    for m in MONTHS:
        lm = log[log.month == m]
        total_in = int(lm[lm.kind == "in"]["rows"].sum())
        assert total_in == int(lm[lm.kind.isin(["kept", "dropped"])]["rows"].sum()), m
        area = read_csv(os.path.join(out, m, "by_area.csv"))
        for company in ("Uber", "Lyft"):
            lc = lm[lm.company == company]
            kept = int(lc[lc.kind == "kept"]["rows"].sum())
            for measure, reasons in oracle.REASONS.items():
                excluded = int(lc[(lc.kind == "excluded") & lc.reason.isin(reasons)]["rows"].sum())
                n = int(area[area.company == company][measure_n[measure]].sum())
                assert kept == n + excluded, (m, company, measure)


def test_sample_keeps_every_real_reason_nonzero(prepared):
    """Reasons that occur in the real data (docs/data-notes.md) must occur in the sample too."""
    out, _ = prepared
    log = monthly_logs(out)
    must = ["wait_not_comparable", "wait_no_on_scene", "wait_access_a_ride", "wait_before_request",
            "wait_over_max", "pickup_access_a_ride", "pickup_before_request", "pickup_over_max",
            "money_negative_fare", "money_negative_pay", "money_no_miles",
            "driver_pay_over_fare", "request_other_month", "zone_unknown", "other_company"]
    zero = [r for r in must if int(log[log.reason == r]["rows"].sum()) == 0]
    assert not zero, zero


def test_invented_rows_reasons(cfg, tmp_path):
    """Reasons absent from real data, on invented rows only."""
    month = "2026-09"
    tables = prepare.prepare_month(os.path.join(INVENTED, f"fhvhv_tripdata_{month}.parquet"), cfg, str(tmp_path))
    log = read_csv(os.path.join(tmp_path, month, "cleaning_log.csv"))
    ora = oracle.connect(INVENTED, cfg)
    want = oracle.log_counts(ora)
    got = {(r.month, r.company, r.kind, r.reason): int(r.rows) for r in log.itertuples()}
    assert got == want
    assert got[(month, "Lyft", "excluded", "wait_epoch_on_scene")] == 1
    assert got[(month, "Uber", "excluded", "pickup_no_pickup")] == 1
    assert got[(month, "Uber", "excluded", "money_null")] == 1
    assert got[(month, "Lyft", "excluded", "money_null")] == 1
    area = read_csv(os.path.join(tmp_path, month, "by_area.csv"))
    for company in ("Uber", "Lyft"):
        assert_metrics(sum_metrics(area[area.company == company]),
                       oracle.metrics(ora, cfg, f"company='{company}'"), company)
    assert set(tables) >= {"by_area", "by_zone", "cleaning_log"}


# ---------- build: sheet tables ----------

def test_build_returns_eight_tables_with_exact_columns(built):
    assert set(built) == set(COLUMNS)
    for name, cols in COLUMNS.items():
        assert list(built[name].columns) == cols, name


SLICES = {
    "all": ("TRUE", lambda d: d),
    "uber": ("company='Uber'", lambda d: d[d.company == "Uber"]),
    "lyft": ("company='Lyft'", lambda d: d[d.company == "Lyft"]),
    "airports_weekday_7_9_uber": ("company='Uber' AND area='Airports' AND day_type='weekday' AND hour IN (7, 8)",
                                  lambda d: d[(d.company == "Uber") & (d.area == "Airports")
                                              & (d.day_type == "weekday") & d.hour.isin([7, 8])]),
    "manhattan_weekend_lyft": ("company='Lyft' AND area='Manhattan' AND day_type='weekend'",
                               lambda d: d[(d.company == "Lyft") & (d.area == "Manhattan")
                                           & (d.day_type == "weekend")]),
    "brooklyn_17_19": ("area='Brooklyn' AND hour IN (17, 18)",
                       lambda d: d[(d.area == "Brooklyn") & d.hour.isin([17, 18])]),
    "one_month": ("file_month='2026-03'", lambda d: d[d.month == "2026-03"]),
}


@pytest.mark.parametrize("name", list(SLICES))
def test_by_area_slices(name, tables, ora, cfg):
    where, pick = SLICES[name]
    want = oracle.metrics(ora, cfg, f"file_month IN ({in_list(WINDOW)}) AND {where}")
    assert want["trips"] > 0
    window = tables["by_area"][tables["by_area"].period == "window"]
    assert_metrics(sum_metrics(pick(window)), want, name)


def test_by_zone_slice_jfk(tables, ora, cfg):
    d = tables["by_zone"]
    want = oracle.metrics(ora, cfg, f"file_month IN ({in_list(WINDOW)}) AND zone_id = 132")
    assert want["trips"] > 0
    assert_metrics(sum_metrics(d[d.zone_id == 132]), want, "zone 132")


def test_sheet_months_and_period(tables):
    """Window months are 'window'; the month a year before the newest is 'year_ago'."""
    for name in ("by_area", "price_match", "wait_by_price"):
        d = tables[name]
        assert sorted(d["month"].unique()) == SHEET_MONTHS, name
        assert set(d[d.month == YEAR_AGO]["period"]) == {"year_ago"}, name
        assert set(d[d.month != YEAR_AGO]["period"]) == {"window"}, name


def test_sheet_year_ago_rows_equal_the_stored_month(tables, prepared):
    out, _ = prepared
    for name in ("by_area", "price_match", "wait_by_price"):
        got = tables[name][tables[name].period == "year_ago"].drop(columns="period").reset_index(drop=True)
        want = read_csv(os.path.join(out, YEAR_AGO, f"{name}.csv"))
        assert len(got) == len(want), name
        assert_frames(got, want, MONTHLY_GRAIN[name], name, PRICE_COLS if name == "price_match" else
                      (WAIT_COLS if name == "wait_by_price" else oracle.METRICS))


def test_by_zone_is_window_summed_cell_by_cell(tables, ora, cfg):
    want = oracle.grouped(ora, cfg, ["company", "zone_id", "hour", "day_type"],
                          f"file_month IN ({in_list(WINDOW)})")
    got = tables["by_zone"].copy()
    got["zone_id"] = got["zone_id"].astype(int)
    want["zone_id"] = want["zone_id"].astype(int)
    assert len(got) == len(want), "one row per company x zone x hour x day_type over the whole window"
    assert_frames(got, want, GRAIN["by_zone"], "by_zone")


def test_area_values_and_sum_equals_total(tables, cfg):
    z = cfg["zones"]
    allowed = set(z["area_by_borough"].values()) | {z["area_airports"], z["area_unknown"]}
    d = tables["by_area"][tables["by_area"].period == "window"]
    assert set(d["area"]) <= allowed and len(allowed) == 7
    assert set(d["company"]) == {"Uber", "Lyft"}, "no other license codes"
    total = sum_metrics(d)
    by_area = d.groupby("area")[oracle.METRICS].sum().sum()
    assert_metrics(by_area, total, "sum over area")


def test_trend_equals_recount(tables, ora, cfg):
    d = tables["trend"].copy()
    assert sorted(d["year"].astype(int).unique().tolist()) == TREND_YEARS
    want = oracle.grouped(ora, cfg, ["company", "area", "CAST(left(file_month, 4) AS INTEGER) AS year"],
                          "right(file_month, 2) = '09'")
    d["year"] = d["year"].astype(int)
    want["year"] = want["year"].astype(int)
    assert len(d) == len(want)
    assert_frames(d, want, GRAIN["trend"], "trend")


def test_trend_wait_comparable_from(tables):
    """Uber wait from 2021, Lyft wait from 2025-08 (project decision; docs/data-notes.md)."""
    d = tables["trend"].groupby(["company", "year"])[["wait_n", "pickup_n"]].sum()
    assert d.loc[("Uber", 2019), "wait_n"] == 0 and d.loc[("Uber", 2020), "wait_n"] == 0
    assert d.loc[("Uber", 2021), "wait_n"] > 0
    assert d.loc[("Lyft", 2024), "wait_n"] == 0 and d.loc[("Lyft", 2025), "wait_n"] > 0


def test_time_to_pickup_counted_without_on_scene(tables, ora):
    """Lyft 2024: on-scene almost always empty, time to pickup still counted."""
    assert ora.sql("SELECT count(*) FROM o WHERE company='Lyft' AND file_month='2024-09' AND os IS NULL").fetchone()[0] > 0
    d = tables["trend"].groupby(["company", "year"])["pickup_n"].sum()
    assert d.loc[("Lyft", 2024)] > 0


def test_cleaning_log_table_is_monthly_logs(tables, prepared):
    out, _ = prepared
    got = tables["cleaning_log"]
    assert sorted(got["month"].unique()) == MONTHS
    want = monthly_logs(out)
    key = ["month", "company", "kind", "reason"]
    merged = got.merge(want, on=key, suffixes=("", "_m"), how="outer", indicator=True)
    assert (merged["_merge"] == "both").all()
    assert (merged["rows"].astype(int) == merged["rows_m"].astype(int)).all()


def test_zones(tables, cfg):
    z = tables["zones"]
    assert len(z) == 265 and sorted(z["zone_id"].astype(int)) == list(range(1, 266))
    z = z.set_index("zone_id")
    assert z.loc[132, "area"] == "Airports" and z.loc[1, "area"] == "Airports" and z.loc[138, "area"] == "Airports"
    assert z.loc[264, "area"] == cfg["zones"]["area_unknown"] and z.loc[265, "area"] == cfg["zones"]["area_unknown"]
    assert z.loc[132, "zone"] == "JFK Airport" and z.loc[4, "borough"] == "Manhattan"
    lo, hi = cfg["zones"]["lon_range"]
    la, lb = cfg["zones"]["lat_range"]
    shaped = z.drop(index=[264, 265])
    assert pd.to_numeric(shaped["lon"]).between(lo, hi).all()
    assert pd.to_numeric(shaped["lat"]).between(la, lb).all()
    for zid in (264, 265):
        assert pd.isna(z.loc[zid, "lon"]) or z.loc[zid, "lon"] in ("", None)
        assert pd.isna(z.loc[zid, "lat"]) or z.loc[zid, "lat"] in ("", None)
    assert abs(float(z.loc[132, "lon"]) - (-73.786)) < 0.03 and abs(float(z.loc[132, "lat"]) - 40.643) < 0.03


def test_meta(tables, cfg):
    m = tables["meta"]
    assert list(m["key"]) == ["data_month", "period_start", "period_end", "source", "built_at", "run_id"]
    v = dict(zip(m["key"], m["value"]))
    assert v["data_month"] == "2026-09" and v["period_start"] == "2025-10" and v["period_end"] == "2026-09"
    assert v["source"] == cfg["source"]["description"]
    assert v["built_at"] == "2026-11-10T12:00:00Z" and v["run_id"] == RUN_ID


# ---------- CSV rules ----------

def test_write_tables_csv_rules(built, tmp_path):
    tables = built
    build_mod.write_tables(tables, str(tmp_path))
    counts = set(oracle.COUNTS) | {"rows", "hour", "dow", "zone_id", "year", "lyft_n"}
    for name, cols in COLUMNS.items():
        path = os.path.join(tmp_path, f"{name}.csv")
        with open(path, encoding="utf-8") as fh:
            header = fh.readline().strip().split(",")
        assert header == cols, name
        raw = pd.read_csv(path, dtype=str, keep_default_na=False)
        for c in cols:
            if c in counts:
                assert raw[c].str.fullmatch(r"-?\d+").all(), (name, c)
            if c == "month":
                assert raw[c].str.fullmatch(r"\d{4}-\d{2}").all(), name
        back = read_csv(path)
        for c in cols:
            if c.endswith("_sum") or c.endswith("_sum_s") or c in ("lon", "lat"):
                a = pd.to_numeric(back[c], errors="coerce").to_numpy()
                b = pd.to_numeric(tables[name][c], errors="coerce").to_numpy()
                same = (a == b) | (pd.isna(a) & pd.isna(b))
                assert same.all(), (name, c, "floats must round-trip exactly")
        if name in GRAIN:
            assert sorted_by(back, GRAIN[name]), (name, "sorted by grain")
    for name in ("by_area", "by_zone", "trend"):
        df = pd.read_csv(os.path.join(tmp_path, f"{name}.csv"), dtype=str, keep_default_na=False)
        assert not (df[[c for c in oracle.METRICS]] == "").any().any(), "a sum over no trips is 0, never empty"


def test_monthly_csv_sorted_and_month_text(prepared):
    out, _ = prepared
    for m in MONTHS:
        for name in MONTHLY_GRAIN:
            path = os.path.join(out, m, f"{name}.csv")
            raw = pd.read_csv(path, dtype=str, keep_default_na=False)
            if "month" in raw:
                assert (raw["month"] == m).all()
            back = read_csv(path)
            assert sorted_by(back, MONTHLY_GRAIN[name]), (m, name)


# ---------- refusals ----------

def copy_month(src_dir, dst_dir, month, sidecar=True):
    name = f"fhvhv_tripdata_{month}.parquet"
    shutil.copyfile(os.path.join(src_dir, name), os.path.join(dst_dir, name))
    if sidecar:
        shutil.copyfile(os.path.join(src_dir, name + ".meta.json"), os.path.join(dst_dir, name + ".meta.json"))
    for f in ("taxi_zone_lookup.csv", "taxi_zones.zip"):
        if not os.path.exists(os.path.join(dst_dir, f)):
            shutil.copyfile(os.path.join(src_dir, f), os.path.join(dst_dir, f))


def test_prepare_all_refuses_incomplete_download(cfg, tmp_path):
    raw, out = tmp_path / "raw", tmp_path / "out"
    raw.mkdir()
    out.mkdir()
    copy_month(SAMPLE, raw, "2026-08")
    copy_month(SAMPLE, raw, "2026-09", sidecar=False)
    with pytest.raises(prepare.PrepareError):
        prepare.prepare_all(cfg, raw_dir=str(raw), out_dir=str(out))
    assert os.listdir(out) == [], "nothing is written when a file is incomplete"


def test_unmapped_zone_raises(cfg, tmp_path):
    raw, out = tmp_path / "raw", tmp_path / "out"
    raw.mkdir()
    out.mkdir()
    copy_month(SAMPLE, raw, "2026-09")
    lookup = os.path.join(raw, "taxi_zone_lookup.csv")
    text = open(lookup, encoding="utf-8").read()
    text = re.sub(r'^4,"Manhattan"', '4,"Atlantis"', text, flags=re.M)
    assert '4,"Atlantis"' in text
    open(lookup, "w", encoding="utf-8").write(text)
    with pytest.raises(prepare.PrepareError):
        prepare.prepare_all(cfg, raw_dir=str(raw), out_dir=str(out))


# ---------- prices: same trips and price bands ----------

def test_sample_has_matched_prices_and_every_band(ora, cfg):
    pm = oracle.price_match(ora, cfg)
    assert pm["lyft_n"].sum() >= 200, "the sample must hold matched Lyft/Uber cells"
    bands = set(oracle.wait_by_price(ora, cfg)["price_band"])
    assert bands == set(BAND_ORDER)


def test_monthly_price_match_equals_recount(prepared, ora, cfg):
    out, _ = prepared
    got = pd.concat([read_csv(os.path.join(out, m, "price_match.csv")) for m in MONTHS])
    want = oracle.price_match(ora, cfg)
    assert len(got) == len(want)
    assert_frames(got, want, MONTHLY_GRAIN["price_match"], "price_match", PRICE_COLS)
    dist, hours = oracle.band_labels(cfg)
    assert set(got["dist_band"]) <= set(dist) and set(got["hour_band"]) <= set(hours)


def test_monthly_wait_by_price_equals_recount(prepared, ora, cfg):
    out, _ = prepared
    got = pd.concat([read_csv(os.path.join(out, m, "wait_by_price.csv")) for m in MONTHS])
    want = oracle.wait_by_price(ora, cfg)
    assert len(got) == len(want)
    assert_frames(got, want, MONTHLY_GRAIN["wait_by_price"], "wait_by_price", WAIT_COLS)


def test_wait_by_price_adds_up_to_by_area(prepared):
    out, _ = prepared
    keys = ["company", "area", "month", "hour", "day_type"]
    for m in MONTHS:
        bands = read_csv(os.path.join(out, m, "wait_by_price.csv")).groupby(keys)[WAIT_COLS].sum()
        area = read_csv(os.path.join(out, m, "by_area.csv")).groupby(keys)[WAIT_COLS].sum()
        assert bands.sort_index().equals(area.sort_index()), m


def test_sheet_price_tables_are_monthly_tables(tables, prepared):
    out, _ = prepared
    for name, values in (("price_match", PRICE_COLS), ("wait_by_price", WAIT_COLS)):
        got = tables[name].drop(columns="period")
        want = pd.concat([read_csv(os.path.join(out, m, f"{name}.csv")) for m in SHEET_MONTHS])
        assert len(got) == len(want), name
        assert_frames(got, want, MONTHLY_GRAIN[name], name, values)
