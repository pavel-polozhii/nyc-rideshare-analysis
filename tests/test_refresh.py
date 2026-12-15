"""Contract tests for docs/refresh.md (src/refresh.py).

The outside world (the data host, Google) is replaced through `deps`; preparation, building and the
writer are the real code, run on the committed sample. The "new" month is the sample's 2026-09.
"""
import copy
import datetime as dt
import os
import shutil

import pytest

from src import download, prepare, refresh, settings
from tests.fake_sheets import FakeBook

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = os.path.join(HERE, "fixtures", "raw")
NEW = "2026-09"
TODAY = dt.date(2026, 11, 10)


@pytest.fixture(scope="session")
def prepared_sample(tmp_path_factory):
    """All sample months prepared once; tests copy what they need."""
    out = tmp_path_factory.mktemp("prepared")
    prepare.prepare_all(settings.load(), raw_dir=SAMPLE, out_dir=str(out))
    return out


@pytest.fixture
def world(tmp_path, prepared_sample):
    """cfg pointing at temp folders; data/monthly holds every sample month except NEW."""
    cfg = copy.deepcopy(settings.load())
    monthly, raw, sheets = tmp_path / "monthly", tmp_path / "raw", tmp_path / "sheets"
    shutil.copytree(prepared_sample, monthly)
    shutil.rmtree(monthly / NEW)
    raw.mkdir()
    cfg["download"]["raw_dir"] = str(raw)
    cfg["prepare"]["monthly_dir"] = str(monthly)
    cfg["prepare"]["sheets_dir"] = str(sheets)
    cfg["download"]["pause_between_files_s"] = 0   # no real host here; keeps the suite fast
    return cfg


class Outside:
    """Fake data host and Google. `published` = months whose files exist."""

    def __init__(self, published=(NEW,), state=None):
        self.published = set(published)
        self.state = state          # force a probe state for every file
        self.calls = []
        self.book = FakeBook()

    def probe(self, url, cfg):
        self.calls.append(("probe", url))
        name = url.rsplit("/", 1)[-1]
        if self.state:
            return download.Probe(self.state, None, None)
        if name.startswith("fhvhv_tripdata_"):
            month = name[len("fhvhv_tripdata_"):-len(".parquet")]
            if month not in self.published:
                return download.Probe("not_published", None, None)
        return download.Probe("published", os.path.getsize(os.path.join(SAMPLE, name)),
                              "Thu, 29 Oct 2026 13:56:04 GMT")

    def fetch(self, url, dest, cfg, sleep=None):
        self.calls.append(("fetch", url))
        name = url.rsplit("/", 1)[-1]
        shutil.copyfile(os.path.join(SAMPLE, name), dest)
        side = name if name.endswith(".parquet") else f"fhvhv_tripdata_{NEW}.parquet"
        shutil.copyfile(os.path.join(SAMPLE, side + ".meta.json"), dest + ".meta.json")
        return "downloaded"

    def open_book(self, cfg, target):
        self.calls.append(("open_book", target))
        return self.book

    def deps(self):
        return {"probe": self.probe, "fetch": self.fetch, "open_book": self.open_book}

    def called(self, kind):
        return [c for c in self.calls if c[0] == kind]


def monthly_listing(cfg):
    return sorted(os.listdir(cfg["prepare"]["monthly_dir"]))


# ---------- nothing new, freshness, host trouble ----------

def test_nothing_new_and_fresh_changes_nothing(world):
    out = Outside(published=())
    before = monthly_listing(world)
    res = refresh.run(world, TODAY, "live", write_enabled=True, deps=out.deps())
    assert res.state == "nothing_new" and res.month is None
    assert out.called("probe") and out.called("probe")[0][1].endswith(f"fhvhv_tripdata_{NEW}.parquet")
    assert not out.called("fetch") and not out.called("open_book")
    assert monthly_listing(world) == before
    assert not os.path.exists(world["prepare"]["sheets_dir"])


def test_stale_data_is_red(world):
    # newest stored month is 2026-08: last day 2026-08-31, + 75 days = 2026-11-14
    out = Outside(published=())
    assert refresh.run(world, dt.date(2026, 11, 14), "live", write_enabled=True, deps=out.deps()).state == "nothing_new"
    with pytest.raises(refresh.RefreshError) as err:
        refresh.run(world, dt.date(2026, 11, 15), "live", write_enabled=True, deps=out.deps())
    assert "2026-08" in str(err.value)


@pytest.mark.parametrize("state", ["blocked", "error"])
def test_host_trouble_is_red_not_nothing_new(world, state):
    world["download"]["retry_pause_s"] = 0
    out = Outside(state=state)
    with pytest.raises(refresh.RefreshError):
        refresh.run(world, TODAY, "live", write_enabled=True, deps=out.deps())
    assert not out.called("fetch")


def test_stale_reason_unit():
    cfg = settings.load()
    assert refresh.stale("2026-09", dt.date(2026, 12, 14), cfg) is None    # 2026-09-30 + 75 = 2026-12-14
    msg = refresh.stale("2026-09", dt.date(2026, 12, 15), cfg)
    assert msg and "2026-09" in msg
    assert refresh.stale("2026-02", dt.date(2026, 5, 14), cfg) is None     # 28.02 + 75 = 14.05
    assert refresh.stale("2026-02", dt.date(2026, 5, 15), cfg)


def test_stored_months(world):
    months = refresh.stored_months(world)
    assert months == sorted(months) and NEW not in months and months[-1] == "2026-08"


# ---------- a new month ----------

def test_new_month_dry_run_builds_but_writes_nothing(world):
    out = Outside()
    res = refresh.run(world, TODAY, "live", write_enabled=False, deps=out.deps())
    assert res.state == "dry_run" and res.month == NEW
    assert NEW in monthly_listing(world)
    meta = open(os.path.join(world["prepare"]["sheets_dir"], "meta.csv"), encoding="utf-8").read()
    assert "period_end,2026-09" in meta and "period_start,2025-10" in meta
    assert not out.called("open_book") and out.book.calls == []
    fetched = [c[1].rsplit("/", 1)[-1] for c in out.called("fetch")]
    assert fetched == [f"fhvhv_tripdata_{NEW}.parquet", "taxi_zone_lookup.csv", "taxi_zones.zip"]


def test_new_month_written(world):
    out = Outside()
    res = refresh.run(world, TODAY, "live", write_enabled=True, deps=out.deps())
    assert res.state == "written" and res.month == NEW
    assert out.called("open_book") == [("open_book", "live")]
    meta = dict(row for row in out.book.tab("meta").grid()[1:])
    assert meta["data_month"] == NEW and meta["run_id"].endswith("-" + NEW)
    assert out.book.tab("by_area").row_count > 1


def test_bad_new_month_is_red_and_leaves_monthly_untouched(world):
    world["new_month_checks"]["driver_share"] = [2.0, 3.0]   # impossible bounds
    out = Outside()
    before = monthly_listing(world)
    with pytest.raises(refresh.RefreshError) as err:
        refresh.run(world, TODAY, "live", write_enabled=True, deps=out.deps())
    assert "driver" in str(err.value).lower()
    assert monthly_listing(world) == before
    assert not out.called("open_book")


def test_write_error_is_red(world):
    out = Outside()
    out.book.switch_fault = "error"
    with pytest.raises(refresh.RefreshError):
        refresh.run(world, TODAY, "live", write_enabled=True, deps=out.deps())


def test_pretend_month_rewrites_it_to_target(world, prepared_sample):
    shutil.copytree(os.path.join(prepared_sample, NEW), os.path.join(world["prepare"]["monthly_dir"], NEW))
    out = Outside()
    res = refresh.run(world, TODAY, "test", month=NEW, write_enabled=True, deps=out.deps())
    assert res.state == "written" and res.month == NEW
    assert out.called("open_book") == [("open_book", "test")]
    assert monthly_listing(world).count(NEW) == 1


def test_pretend_month_not_published_is_red(world):
    out = Outside(published=())
    with pytest.raises(refresh.RefreshError):
        refresh.run(world, TODAY, "test", month="2026-10", write_enabled=True, deps=out.deps())


# ---------- check_new_month ----------

def test_check_new_month_clean_and_broken(prepared_sample, tmp_path):
    cfg = settings.load()
    raw_file = os.path.join(SAMPLE, f"fhvhv_tripdata_{NEW}.parquet")
    monthly = tmp_path / "m"
    shutil.copytree(os.path.join(prepared_sample, NEW), monthly / NEW)
    assert refresh.check_new_month(NEW, str(monthly), raw_file, cfg) == []
    path = monthly / NEW / "by_area.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    head, row = lines[0].split(","), lines[1].split(",")
    i = head.index("trips")
    row[i] = str(int(row[i]) + 1)
    lines[1] = ",".join(row)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    problems = refresh.check_new_month(NEW, str(monthly), raw_file, cfg)
    assert problems and any("trips" in p.lower() or "rows" in p.lower() for p in problems)
