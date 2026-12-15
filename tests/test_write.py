"""Contract tests for docs/write.md (src/write.py) against the fake book in tests/fake_sheets.py."""
import copy

import pytest

from src import settings
from src import write as w
from tests.fake_sheets import FakeBook

RUN1, RUN2 = "run-1", "run-2"
NAMES = ["by_area", "by_zone", "zones", "trend", "price_match", "wait_by_price", "cleaning_log", "meta"]


@pytest.fixture
def cfg():
    return copy.deepcopy(settings.load())


def tables(run_id, n_area=5, zone_rows=None):
    """Small typed tables in the shape read_tables returns."""
    metrics = ["trips", "wait_n", "wait_sum_s"]
    by_area = [["company", "area", "month", "hour", "dow", "day_type"] + metrics]
    for i in range(n_area):
        by_area.append(["Uber", "Manhattan", "2026-09", i % 24, 1 + i % 7, "weekday", 10 + i, 8 + i, 1234.5 + i])
    return {
        "by_area": by_area,
        "by_zone": [["company", "zone_id", "hour", "day_type"] + metrics,
                    ["Lyft", 132, 8, "weekday", 3, 2, 600.25]],
        "zones": zone_rows or [["zone_id", "zone", "borough", "area", "lon", "lat"],
                               [132, "JFK Airport", "Queens", "Airports", -73.786, 40.643],
                               [264, "N/A", "Unknown", "Unknown / outside NYC", "", ""]],
        "trend": [["company", "area", "year"] + metrics, ["Uber", "Bronx", 2021, 7, 7, 900.0]],
        "price_match": [["month", "period", "area", "dist_band", "hour_band", "day_type", "lyft_n",
                         "lyft_fare_sum", "uber_fare_at_lyft_mix_sum", "lyft_pay_sum", "uber_pay_at_lyft_mix_sum"],
                        ["2026-09", "window", "Manhattan", "0-2", "06-09", "weekday", 60, 850.5, 910.25, 600.0, 640.125]],
        "wait_by_price": [["company", "area", "month", "period", "hour", "day_type", "price_band", "wait_n",
                           "wait_over_10m"], ["Uber", "Bronx", "2026-09", "window", 7, "weekday", "low", 40, 6]],
        "cleaning_log": [["month", "company", "kind", "reason", "rows"], ["2026-09", "all", "in", "all", 20]],
        "meta": [["key", "value"], ["data_month", "2026-09"], ["run_id", run_id]],
    }


def trimmed(rows):
    out = []
    for row in rows:
        row = list(row)
        while row and row[-1] == "":
            row.pop()
        out.append(row)
    while out and not out[-1]:
        out.pop()
    return out


def working(book):
    return {n: book.tab(n).grid() for n in NAMES}


def assert_working_equals(book, t):
    for n in NAMES:
        tab = book.tab(n)
        assert tab.grid() == trimmed(t[n]), n
        assert (tab.row_count, tab.col_count) == (len(t[n]), len(t[n][0])), (n, "exact size, no tail")


def switch_calls(book):
    return [d for m, d in book.calls if m == "batch_update" and d["switch"]]


# ---------- read_tables ----------

def test_read_tables_types_and_order(cfg, tmp_path):
    files = {
        "by_area": "company,area,month,hour,dow,day_type,trips,wait_sum_s\nUber,Manhattan,2026-09,7,1,weekday,12,345.75\n",
        "by_zone": "company,zone_id,hour,day_type,trips,fare_sum\nLyft,132,8,weekday,3,61.5\n",
        "zones": "zone_id,zone,borough,area,lon,lat\n132,JFK Airport,Queens,Airports,-73.786,40.643\n264,N/A,Unknown,Unknown / outside NYC,,\n",
        "trend": "company,area,year,trips,miles_sum\nUber,Bronx,2021,7,12.0\n",
        "price_match": "month,period,area,dist_band,hour_band,day_type,lyft_n,lyft_fare_sum\n2025-09,year_ago,Bronx,2-5,06-09,weekday,12,301.25\n",
        "wait_by_price": "company,area,month,period,hour,day_type,price_band,wait_n,wait_over_10m\nUber,Bronx,2026-09,window,5,weekday,normal,40,6\n",
        "cleaning_log": "month,company,kind,reason,rows\n2026-09,all,in,all,20\n",
        "meta": "key,value\ndata_month,2026-09\nrun_id,r1\n",
    }
    for name, text in files.items():
        (tmp_path / f"{name}.csv").write_text(text, encoding="utf-8")
    t = w.read_tables(cfg, str(tmp_path))
    assert list(t) == cfg["sheets"]["tables"]
    assert t["by_area"][1] == ["Uber", "Manhattan", "2026-09", 7, 1, "weekday", 12, 345.75]
    assert type(t["by_area"][1][3]) is int and type(t["by_area"][1][7]) is float
    assert t["by_zone"][1] == ["Lyft", 132, 8, "weekday", 3, 61.5]
    assert t["zones"][2] == [264, "N/A", "Unknown", "Unknown / outside NYC", "", ""]
    assert type(t["zones"][1][4]) is float
    assert t["trend"][1] == ["Uber", "Bronx", 2021, 7, 12.0] and type(t["trend"][1][4]) is float
    assert t["cleaning_log"][1] == ["2026-09", "all", "in", "all", 20]
    assert t["price_match"][1] == ["2025-09", "year_ago", "Bronx", "2-5", "06-09", "weekday", 12, 301.25]
    assert type(t["price_match"][1][6]) is int and type(t["price_match"][1][7]) is float
    assert t["wait_by_price"][1] == ["Uber", "Bronx", "2026-09", "window", 5, "weekday", "normal", 40, 6]
    assert t["meta"][1] == ["data_month", "2026-09"]


# ---------- the write ----------

def test_first_write_creates_tabs_and_equals_tables(cfg):
    book, t = FakeBook(), tables(RUN1)
    w.write(book, t, cfg, RUN1)
    assert_working_equals(book, t)
    assert [x.title for x in book.tabs if not x.title.startswith(cfg["sheets"]["stage_prefix"])] == NAMES


def test_drafts_hidden_sized_and_removed(cfg):
    book, t = FakeBook(), tables(RUN1)
    warnings = w.write(book, t, cfg, RUN1)
    assert warnings == []
    prefix = cfg["sheets"]["stage_prefix"]
    assert [x.title for x in book.tabs] == NAMES, "only the working tabs remain after a write"
    assert all(not x.hidden for x in book.tabs)
    first = next(d for m, d in book.calls if m == "batch_update" and not d["switch"])
    props = [r["updateSheetProperties"]["properties"] for r in first["requests"] if "updateSheetProperties" in r]
    sized = {p["sheetId"]: (p["gridProperties"]["rowCount"], p["gridProperties"]["columnCount"], p.get("hidden"))
             for p in props}
    assert len(sized) == len(NAMES)
    assert sorted(v for v in sized.values()) == sorted((len(t[n]), len(t[n][0]), True) for n in NAMES)
    deletes = [r for m, d in book.calls if m == "batch_update" for r in d["requests"] if "deleteSheet" in r]
    assert len(deletes) == len(NAMES)
    assert book.calls[-1][0] == "batch_update" and "deleteSheet" in book.calls[-1][1]["requests"][0]
    assert not any(x.title.startswith(prefix) for x in book.tabs)


def test_draft_removal_failure_is_a_warning(cfg):
    book, t = FakeBook(), tables(RUN1)
    book.fail_delete = True
    warnings = w.write(book, t, cfg, RUN1)
    assert len(warnings) == 1
    assert_working_equals(book, t)


def test_second_write_does_not_duplicate(cfg):
    book, t = FakeBook(), tables(RUN1)
    w.write(book, t, cfg, RUN1)
    t2 = tables(RUN2)
    w.write(book, t2, cfg, RUN2)
    assert_working_equals(book, t2)
    assert len(book.tabs) == len(NAMES), "no extra tabs"


def test_shorter_table_leaves_no_tail(cfg):
    book = FakeBook()
    w.write(book, tables(RUN1, n_area=40), cfg, RUN1)
    t2 = tables(RUN2, n_area=3)
    w.write(book, t2, cfg, RUN2)
    assert_working_equals(book, t2)
    assert book.tab("by_area").row_count == 4


def test_every_value_write_is_raw_to_a_draft_and_within_chunk(cfg):
    cfg["sheets"]["chunk_bytes"] = 400
    book, t = FakeBook(), tables(RUN1, n_area=60)
    w.write(book, t, cfg, RUN1)
    updates = [d for m, d in book.calls if m == "values_update"]
    assert len(updates) > len(NAMES), "a big table must be split into several requests"
    prefix = cfg["sheets"]["stage_prefix"]
    for d in updates:
        assert d["params"] == {"valueInputOption": "RAW"}
        assert d["bytes"] <= 400
        assert d["range"].startswith(f"'{prefix}"), "values go only to drafts"
    assert_working_equals(book, t)


def test_single_row_over_chunk_raises(cfg):
    cfg["sheets"]["chunk_bytes"] = 40
    book = FakeBook()
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN1), cfg, RUN1)


def test_reads_are_unformatted(cfg):
    book = FakeBook()
    w.write(book, tables(RUN1), cfg, RUN1)
    reads = [d for m, d in book.calls if m == "values_get"]
    assert reads and all(d["params"].get("valueRenderOption") == "UNFORMATTED_VALUE" for d in reads)


def test_one_switch_with_every_table(cfg):
    book = FakeBook()
    w.write(book, tables(RUN1), cfg, RUN1)
    sw = switch_calls(book)
    assert len(sw) == 1
    ids = {x.title: x.id for x in book.tabs}
    pasted = {r["copyPaste"]["destination"]["sheetId"] for r in sw[0]["requests"] if "copyPaste" in r}
    assert pasted == {ids[n] for n in NAMES}


def test_month_stays_text(cfg):
    book = FakeBook()
    w.write(book, tables(RUN1), cfg, RUN1)
    assert book.tab("by_area").cells[(1, 2)] == "2026-09"
    assert isinstance(book.tab("by_area").cells[(1, 3)], int)


def test_run_id_must_match_meta(cfg):
    book = FakeBook()
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN1), cfg, RUN2)
    assert book.calls == [], "refused before touching the book"


# ---------- failures keep the working tabs ----------

def prepared_book(cfg):
    book = FakeBook()
    w.write(book, tables(RUN1), cfg, RUN1)
    book.calls.clear()
    book._values_updates = 0
    return book, working(book)


def test_failure_mid_values_keeps_working_tabs(cfg):
    book, before = prepared_book(cfg)
    book.fail_values_update_at = 3
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN2, n_area=10), cfg, RUN2)
    assert working(book) == before
    assert not switch_calls(book)


def test_corrupted_draft_is_caught_before_switch(cfg):
    book, before = prepared_book(cfg)
    book.corrupt_values_update_at = 2
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN2), cfg, RUN2)
    assert working(book) == before
    assert not switch_calls(book)


def test_switch_error_keeps_working_tabs(cfg):
    book, before = prepared_book(cfg)
    book.switch_fault = "error"
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN2), cfg, RUN2)
    assert working(book) == before
    assert len(switch_calls(book)) == 1, "no retry after a non-network error"


def test_switch_timeout_after_apply_is_success_without_retry(cfg):
    book, _ = prepared_book(cfg)
    book.switch_fault = "timeout_after"
    t2 = tables(RUN2)
    w.write(book, t2, cfg, RUN2)
    assert_working_equals(book, t2)
    assert len(switch_calls(book)) == 1
    assert ("values_get", {"range": "'meta'", "params": {"valueRenderOption": "UNFORMATTED_VALUE"}}) in book.calls


def test_switch_timeout_before_apply_retries_once(cfg):
    book, _ = prepared_book(cfg)
    book.switch_fault = "timeout_before"
    t2 = tables(RUN2)
    w.write(book, t2, cfg, RUN2)
    assert_working_equals(book, t2)
    assert len(switch_calls(book)) == 2


def test_switch_timeout_twice_raises_and_keeps_working(cfg):
    book, before = prepared_book(cfg)
    book.switch_fault, book.switch_fault_times = "timeout_before", 2
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN2), cfg, RUN2)
    assert working(book) == before
    assert len(switch_calls(book)) == 2


# ---------- open_book ----------

def test_open_book_without_key_or_id_raises(cfg, monkeypatch, tmp_path):
    monkeypatch.setenv("GOOGLE_KEY_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setenv(cfg["sheets"]["targets"]["test"], "some-id")
    with pytest.raises(w.WriteError):
        w.open_book(cfg, "test")
    key = tmp_path / "key.json"
    key.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("GOOGLE_KEY_FILE", str(key))
    monkeypatch.delenv(cfg["sheets"]["targets"]["test"], raising=False)
    with pytest.raises(w.WriteError):
        w.open_book(cfg, "test")
    with pytest.raises(w.WriteError):
        w.open_book(cfg, "staging")
