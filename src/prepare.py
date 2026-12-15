"""Turns raw monthly trip files into monthly aggregates and a cleaning log (docs/prepare.md)."""
import json
import re
import sys
from pathlib import Path

import duckdb
import pandas as pd

from src import settings

SQL_DIR = settings.REPO_ROOT / "sql"
MONTH_RE = re.compile(r"\d{4}-\d{2}")


PRICE_BANDS = ["low", "normal", "high", "unbanded"]   # sort order of `price_band`; labels written by sql/wait_by_price.sql
HOURS_PER_DAY = 24


class PrepareError(Exception):
    """Any refusal of prepare or build; the CLI prints it and exits non-zero."""


def run_sql(con, name, params=None):
    """Run sql/<name>.sql with bound parameters; returns the connection (read the result from it)."""
    return con.execute((SQL_DIR / f"{name}.sql").read_text(encoding="utf-8"), params or {})


def _table(con, name, frame):
    """Load a small DataFrame built from the settings as a temp table."""
    con.register("_frame", frame)
    con.execute(f"CREATE OR REPLACE TEMP TABLE {name} AS SELECT * FROM _frame")
    con.unregister("_frame")


def trip_file_pattern(cfg):
    """Regex of a raw trip file name; group 1 is the month. Built from `source.trip_url`."""
    base = cfg["source"]["trip_url"].rsplit("/", 1)[-1]
    before, after = base.split("{month}")
    return re.compile(re.escape(before) + f"({MONTH_RE.pattern})" + re.escape(after))


def lookup_name(cfg):
    return cfg["source"]["zone_lookup_url"].rsplit("/", 1)[-1]


def shapes_name(cfg):
    return cfg["source"]["zone_shapes_url"].rsplit("/", 1)[-1]


def load_zone_area(con, cfg, lookup):
    """Temp table zone_area (zone_id, zone, borough, area) from the lookup; a row that maps to nothing raises."""
    z = cfg["zones"]
    _table(con, "airports", pd.DataFrame({"zone_id": list(z["airports"])}, dtype="int64"))
    _table(con, "unknown_ids", pd.DataFrame({"zone_id": list(z["unknown_ids"])}, dtype="int64"))
    _table(con, "borough_area", pd.DataFrame({"borough": list(z["area_by_borough"]),
                                              "area": list(z["area_by_borough"].values())}))
    _table(con, "area_names", pd.DataFrame({"airports": [z["area_airports"]], "unknown": [z["area_unknown"]]}))
    run_sql(con, "zone_area", {"lookup": str(lookup)})
    bad = con.execute("SELECT zone_id, borough FROM zone_area WHERE area IS NULL ORDER BY zone_id").fetchall()
    if bad:
        raise PrepareError(f"zone lookup rows that map to no area (zone_id, borough): {bad}")


def _fmt(x):
    return f"{x:g}"


def band_labels(edges, last_edge=None):
    """Labels of bands given by their lower edges: `0-2`, `2-5`, `10+`; with `last_edge` the last band is
    closed (`20-23`) and hours are zero-padded to two digits."""
    pad = (lambda x: f"{x:02d}") if last_edge is not None else _fmt
    labels = []
    for i, lo in enumerate(edges):
        if i + 1 < len(edges):
            labels.append(f"{pad(lo)}-{pad(edges[i + 1] - (1 if last_edge is not None else 0))}")
        else:
            labels.append(f"{pad(lo)}-{pad(last_edge)}" if last_edge is not None else f"{_fmt(lo)}+")
    return labels


def price_columns(cfg):
    """Names of the five price_match value columns, built from the lower-cased `prices.pair`."""
    a, b = (c.lower() for c in cfg["prices"]["pair"])
    return {"a_n": f"{a}_n", "a_fare_sum": f"{a}_fare_sum", "b_fare_at_a_mix_sum": f"{b}_fare_at_{a}_mix_sum",
            "a_pay_sum": f"{a}_pay_sum", "b_pay_at_a_mix_sum": f"{b}_pay_at_{a}_mix_sum"}


def _load_params(con, cfg, month):
    m, pr = cfg["metrics"], cfg["prices"]
    _table(con, "params", pd.DataFrame({
        "file_month": [month], "long_wait_s": [m["long_wait_s"]], "max_time_s": [m["max_time_s"]],
        "epoch_year": [m["epoch_placeholder_year"]], "aar_yes": [m["access_a_ride_yes"]],
        "shared_yes": [pr["shared_yes"]], "distance_bin_miles": [float(pr["distance_bin_miles"])],
        "min_trips_each": [pr["min_trips_each"]], "band_cell_min_trips": [pr["band_cell_min_trips"]],
        "low_below": [float(pr["low_below"])], "high_from": [float(pr["high_from"])]}))
    _table(con, "price_pair", pd.DataFrame({"side": ["a", "b"], "company": list(pr["pair"])}))
    _table(con, "dist_bands", pd.DataFrame({"lo": [float(x) for x in pr["distance_bands"]],
                                            "label": band_labels(pr["distance_bands"])}))
    _table(con, "hour_bands", pd.DataFrame({"lo": list(pr["hour_bands"]),
                                            "label": band_labels(pr["hour_bands"], HOURS_PER_DAY - 1)}))
    _table(con, "companies", pd.DataFrame({
        "code": list(cfg["companies"]), "name": list(cfg["companies"].values()),
        "wait_from": [m["wait_from"][name] for name in cfg["companies"].values()]}))
    _table(con, "weekend", pd.DataFrame({"dow": cfg["calendar"]["weekend_dows"]}, dtype="int64"))


def write_csv(frame, path):
    """CSV by the contract: header, integers without decimals, floats by repr (round-trip exact)."""
    frame.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")


def fetch_frame(con, name, params=None):
    """Result of sql/<name>.sql as a DataFrame; integer columns (also HUGEINT sums) are int64."""
    cur = run_sql(con, name, params)
    cols = [d[0] for d in cur.description]
    types = [str(d[1]) for d in cur.description]
    frame = pd.DataFrame(cur.fetchall(), columns=cols)
    for col, typ in zip(cols, types):
        if "INT" in typ:
            frame[col] = frame[col].astype("int64")
        elif typ == "DOUBLE":
            frame[col] = frame[col].astype("float64")
    return frame


def _read_sidecar(raw_file):
    path = Path(str(raw_file) + ".meta.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PrepareError(f"{raw_file}: no readable download sidecar ({path.name}): {e}") from e


def prepare_month(raw_file, cfg, out_dir):
    """Aggregate one raw trip file into out_dir/YYYY-MM/; returns the five tables."""
    raw_file = Path(raw_file)
    found = trip_file_pattern(cfg).fullmatch(raw_file.name)
    if not found:
        raise PrepareError(f"not a trip file name: {raw_file.name}")
    month = found.group(1)
    side = _read_sidecar(raw_file)
    con = duckdb.connect()
    try:
        load_zone_area(con, cfg, raw_file.parent / lookup_name(cfg))
        _load_params(con, cfg, month)
        params = {"raw_file": str(raw_file)}
        run_sql(con, "raw_counts", params)
        run_sql(con, "trips", params)
        missing = con.execute("SELECT count(*) FROM trips WHERE area IS NULL").fetchone()[0]
        if missing:
            raise PrepareError(f"{raw_file.name}: {missing} trips start in a zone that is not in the lookup")
        run_sql(con, "metrics")
        tables = {"by_area": fetch_frame(con, "by_area"), "by_zone": fetch_frame(con, "by_zone"),
                  "price_match": fetch_frame(con, "price_match").rename(columns=price_columns(cfg)),
                  "wait_by_price": fetch_frame(con, "wait_by_price", {"band_order": PRICE_BANDS}),
                  "cleaning_log": fetch_frame(con, "cleaning_log")}
    finally:
        con.close()
    target = Path(out_dir) / month
    target.mkdir(parents=True, exist_ok=True)
    for name, frame in tables.items():
        write_csv(frame, target / f"{name}.csv")
    (target / "source.json").write_text(
        json.dumps({"file": raw_file.name, "size": side["size"], "last_modified": side["last_modified"]}),
        encoding="utf-8")
    return tables


def prepare_all(cfg, raw_dir=None, out_dir=None):
    """prepare_month for every trip file in raw_dir; returns the months done, sorted."""
    raw_dir = Path(raw_dir or settings.REPO_ROOT / cfg["download"]["raw_dir"])
    out_dir = Path(out_dir or settings.REPO_ROOT / cfg["prepare"]["monthly_dir"])
    pattern = trip_file_pattern(cfg)
    files = sorted(p for p in raw_dir.iterdir() if pattern.fullmatch(p.name))
    for p in files:
        _read_sidecar(p)
    con = duckdb.connect()
    try:
        load_zone_area(con, cfg, raw_dir / lookup_name(cfg))
    finally:
        con.close()
    for p in files:
        prepare_month(p, cfg, out_dir)
    return [pattern.fullmatch(p.name).group(1) for p in files]


def main():
    try:
        months = prepare_all(settings.load())
    except PrepareError as e:
        print(f"prepare: {e}", file=sys.stderr)
        return 1
    print(f"prepared {len(months)} months: {months[0]} .. {months[-1]}" if months else "no trip files in raw")
    return 0


if __name__ == "__main__":
    sys.exit(main())
