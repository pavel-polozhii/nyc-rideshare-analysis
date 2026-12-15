"""Tests for the downloader contract in docs/download.md (src/settings.py, src/download.py).

All HTTP goes to the scripted local server from conftest.py. Expected values are written out literally.
The test config is the real config/settings.yaml with URLs, raw_dir and pauses overridden; the pauses
and the retry count are set to values that differ from the real file, so a test passes only if the code
reads them from cfg.
"""
import copy
import dataclasses
import json
import re
import time
from pathlib import Path

import pytest

from src import download, settings
from tests.conftest import Delay, Drop, Resource, Status

UA = "nyc-rideshare-analysis (+https://github.com/pavel-polozhii/nyc-rideshare-analysis)"
RETRY_PAUSE = 17          # real file: 900
FILE_PAUSE = 3            # real file: 5
RETRIES = 2               # real file: 3
LM_A = "Tue, 14 Oct 2025 18:03:07 GMT"
LM_B = "Wed, 12 Nov 2025 09:41:55 GMT"
MONTH_IN_URL = re.compile(r"fhvhv_tripdata_(\d{4}-\d{2})\.parquet")


def blob(n: int, seed: int) -> bytes:
    """Deterministic test bytes; different seeds give different contents."""
    return bytes((i * 31 + seed * 7 + i // 251) % 256 for i in range(n))


def trip_path(month: str) -> str:
    return f"/trip-data/fhvhv_tripdata_{month}.parquet"


@pytest.fixture
def base_cfg():
    return copy.deepcopy(settings.load())


@pytest.fixture
def cfg(server, tmp_path, base_cfg):
    c = base_cfg
    c["source"]["trip_url"] = server.url("/trip-data/fhvhv_tripdata_{month}.parquet")
    c["source"]["zone_lookup_url"] = server.url("/misc/taxi_zone_lookup.csv")
    c["source"]["zone_shapes_url"] = server.url("/misc/taxi_zones.zip")
    c["download"]["raw_dir"] = str(tmp_path / "raw")
    c["download"]["retry_pause_s"] = RETRY_PAUSE
    c["download"]["pause_between_files_s"] = FILE_PAUSE
    c["download"]["retries"] = RETRIES
    c["download"]["timeout_s"] = 5
    c["download"]["chunk_bytes"] = 1024
    return c


def assert_user_agent_everywhere(server):
    assert server.requests, "no request reached the server"
    for r in server.requests:
        assert r.headers.get("user-agent") == UA, (r.method, r.path, r.headers)


# --------------------------------------------------------------------------------------------------
# settings.load
# --------------------------------------------------------------------------------------------------

def test_settings_load_default_path_is_repo_relative_not_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c = settings.load()
    assert isinstance(c, dict)
    assert c["source"]["user_agent"] == UA
    assert c["download"]["not_published_server"] == "AmazonS3"
    assert c["download"]["blocked_server"] == "CloudFront"
    assert c["companies"] == {"HV0003": "Uber", "HV0005": "Lyft"}


def test_settings_load_explicit_path(tmp_path):
    p = tmp_path / "other.yaml"
    p.write_text("source:\n  known_published: \"2020-01\"\nanswer: 42\n", encoding="utf-8")
    assert settings.load(str(p)) == {"source": {"known_published": "2020-01"}, "answer": 42}


# --------------------------------------------------------------------------------------------------
# Probe / DownloadError
# --------------------------------------------------------------------------------------------------

def test_probe_is_dataclass_with_contract_fields():
    assert dataclasses.is_dataclass(download.Probe)
    assert {f.name for f in dataclasses.fields(download.Probe)} == {"state", "size", "last_modified"}


def test_download_error_is_exception():
    assert issubclass(download.DownloadError, Exception)


# --------------------------------------------------------------------------------------------------
# probe
# --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("server_name", ["AmazonS3", "CloudFront"])
def test_probe_200_is_published_with_size_and_last_modified(server, cfg, server_name):
    server.add("/f.parquet", Resource(body=b"x" * 12345, last_modified=LM_A, server=server_name))
    p = download.probe(server.url("/f.parquet"), cfg)
    assert p.state == "published"
    assert p.size == 12345
    assert p.last_modified == LM_A
    assert [(r.method, r.path) for r in server.requests] == [("HEAD", "/f.parquet")]
    assert_user_agent_everywhere(server)


def test_probe_200_lowercase_header_names(server, cfg):
    server.add("/f.parquet", Resource(body=b"x" * 777, last_modified=LM_B, lowercase_headers=True))
    p = download.probe(server.url("/f.parquet"), cfg)
    assert (p.state, p.size, p.last_modified) == ("published", 777, LM_B)


@pytest.mark.parametrize("code, server_name, lowercase, expected", [
    (403, "AmazonS3", False, "not_published"),
    (403, "CloudFront", False, "blocked"),
    (403, "AmazonS3", True, "not_published"),      # `server: AmazonS3`
    (403, "CloudFront", True, "blocked"),          # `server: CloudFront`
    (403, "nginx", False, "error"),
    (403, None, False, "error"),                   # no Server header at all
    (404, "AmazonS3", False, "error"),
    (500, "AmazonS3", False, "error"),
    (503, "CloudFront", False, "error"),           # blocked is only a 403
])
def test_probe_status_and_server_header(server, cfg, code, server_name, lowercase, expected):
    server.add("/f.parquet", Resource(body=b"x" * 10, lowercase_headers=lowercase,
                                      head_script=[Status(code, server_name)]))
    p = download.probe(server.url("/f.parquet"), cfg)
    assert p.state == expected
    assert [r.method for r in server.requests] == ["HEAD"]
    assert_user_agent_everywhere(server)


def test_probe_unknown_path_is_not_published(server, cfg):
    # The fake host answers an unknown file the way S3 does: 403, Server: AmazonS3.
    assert download.probe(server.url(trip_path("2031-01")), cfg).state == "not_published"


def test_probe_timeout_is_error_and_uses_timeout_from_cfg(server, cfg):
    cfg["download"]["timeout_s"] = 1
    server.add("/slow.parquet", Resource(body=b"x" * 10, head_script=[Delay(3)]))
    t0 = time.monotonic()
    p = download.probe(server.url("/slow.parquet"), cfg)
    elapsed = time.monotonic() - t0
    assert p.state == "error"
    assert elapsed < 2.5


def test_probe_connection_refused_is_error(cfg, free_port):
    p = download.probe(f"http://127.0.0.1:{free_port}/f.parquet", cfg)
    assert p.state == "error"


# --------------------------------------------------------------------------------------------------
# latest_published (probe_fn injected)
# --------------------------------------------------------------------------------------------------

class FakeHost:
    """probe_fn stand-in. `states[month]` is a list of answers; the last one repeats forever.
    Months not listed answer `not_published`."""

    def __init__(self, states):
        self.states = {m: list(v) for m, v in states.items()}
        self.urls = []

    @property
    def months(self):
        return [MONTH_IN_URL.search(u).group(1) for u in self.urls]

    def __call__(self, *args, **kwargs):
        url = args[0] if args else kwargs["url"]
        self.urls.append(url)
        answers = self.states.get(MONTH_IN_URL.search(url).group(1), ["not_published"])
        state = answers.pop(0) if len(answers) > 1 else answers[0]
        if state == "published":
            return download.Probe(state="published", size=1000, last_modified=LM_A)
        return download.Probe(state=state, size=None, last_modified=None)


def test_latest_published_normal(cfg, server, sleeper):
    host = FakeHost({"2026-09": ["published"], "2026-10": ["published"]})
    assert download.latest_published(cfg, probe_fn=host, sleep=sleeper) == "2026-10"
    assert host.months == ["2026-09", "2026-10", "2026-11"]
    assert host.urls[0] == server.url("/trip-data/fhvhv_tripdata_2026-09.parquet")
    assert sleeper.calls == []


def test_latest_published_known_month_is_the_latest(cfg, sleeper):
    host = FakeHost({"2026-09": ["published"]})
    assert download.latest_published(cfg, probe_fn=host, sleep=sleeper) == "2026-09"
    assert host.months == ["2026-09", "2026-10"]
    assert sleeper.calls == []


def test_latest_published_crosses_year_boundary(cfg, sleeper):
    cfg["source"]["known_published"] = "2026-11"
    host = FakeHost({"2026-11": ["published"], "2026-12": ["published"]})
    assert download.latest_published(cfg, probe_fn=host, sleep=sleeper) == "2026-12"
    assert host.months == ["2026-11", "2026-12", "2027-01"]


@pytest.mark.parametrize("bad", ["blocked", "error"])
def test_latest_published_bad_answer_then_recovers(cfg, sleeper, bad):
    host = FakeHost({"2026-09": ["published"], "2026-10": [bad, "published"]})
    assert download.latest_published(cfg, probe_fn=host, sleep=sleeper) == "2026-10"
    assert host.months == ["2026-09", "2026-10", "2026-10", "2026-11"]
    assert sleeper.calls == [17]


@pytest.mark.parametrize("bad", ["blocked", "error"])
def test_latest_published_bad_beyond_retries_raises(cfg, sleeper, bad):
    host = FakeHost({"2026-09": ["published"], "2026-10": [bad]})
    with pytest.raises(download.DownloadError):
        download.latest_published(cfg, probe_fn=host, sleep=sleeper)
    # first try + RETRIES (2) retries, a pause before each retry
    assert host.months == ["2026-09", "2026-10", "2026-10", "2026-10"]
    assert sleeper.calls == [17, 17]


def test_latest_published_known_month_not_published_raises(cfg, sleeper):
    host = FakeHost({})
    with pytest.raises(download.DownloadError):
        download.latest_published(cfg, probe_fn=host, sleep=sleeper)
    assert host.months == ["2026-09"]
    assert sleeper.calls == []


def test_latest_published_known_month_blocked_beyond_retries_raises(cfg, sleeper):
    host = FakeHost({"2026-09": ["blocked"]})
    with pytest.raises(download.DownloadError):
        download.latest_published(cfg, probe_fn=host, sleep=sleeper)
    assert host.months == ["2026-09", "2026-09", "2026-09"]
    assert sleeper.calls == [17, 17]


# --------------------------------------------------------------------------------------------------
# needed_months
# --------------------------------------------------------------------------------------------------

def test_needed_months_2026_09_contract_example(base_cfg):
    assert download.needed_months("2026-09", base_cfg) == [
        "2019-09", "2020-09", "2021-09", "2022-09", "2023-09", "2024-09", "2025-09",
        "2025-10", "2025-11", "2025-12", "2026-01", "2026-02", "2026-03",
        "2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09",
    ]


def test_needed_months_2026_10(base_cfg):
    assert download.needed_months("2026-10", base_cfg) == [
        "2019-09", "2020-09", "2021-09", "2022-09", "2023-09", "2024-09", "2025-09",
        "2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2026-04",
        "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10",
    ]


def test_needed_months_2026_03_skips_future_september(base_cfg):
    assert download.needed_months("2026-03", base_cfg) == [
        "2019-09", "2020-09", "2021-09", "2022-09", "2023-09", "2024-09",
        "2025-04", "2025-05", "2025-06", "2025-07", "2025-08", "2025-09",
        "2025-10", "2025-11", "2025-12", "2026-01", "2026-02", "2026-03",
    ]


def test_needed_months_2026_08_september_inside_window_not_duplicated(base_cfg):
    assert download.needed_months("2026-08", base_cfg) == [
        "2019-09", "2020-09", "2021-09", "2022-09", "2023-09", "2024-09",
        "2025-09", "2025-10", "2025-11", "2025-12", "2026-01", "2026-02",
        "2026-03", "2026-04", "2026-05", "2026-06", "2026-07", "2026-08",
    ]


def test_needed_months_reads_period_from_cfg(base_cfg):
    base_cfg["period"] = {"window_months": 3, "trend_month": 6, "trend_first_year": 2023}
    assert download.needed_months("2025-01", base_cfg) == [
        "2023-06", "2024-06", "2024-11", "2024-12", "2025-01",
    ]


# --------------------------------------------------------------------------------------------------
# fetch
# --------------------------------------------------------------------------------------------------

def sidecar(dest: str) -> dict:
    return json.loads(Path(dest + ".meta.json").read_text(encoding="utf-8"))


def test_fetch_fresh_download(server, cfg, tmp_path, sleeper):
    body = blob(50_000, 1)
    server.add("/f.parquet", Resource(body=body, last_modified=LM_A))
    dest = str(tmp_path / "f.parquet")
    assert download.fetch(server.url("/f.parquet"), dest, cfg, sleep=sleeper) == "downloaded"
    assert Path(dest).read_bytes() == body
    assert not Path(dest + ".part").exists()
    assert sidecar(dest) == {"url": server.url("/f.parquet"), "size": 50000, "last_modified": LM_A}
    assert [r.method for r in server.requests] == ["HEAD", "GET"]
    assert "range" not in server.requests[1].headers
    assert server.requests[1].status == 200
    assert_user_agent_everywhere(server)
    assert sleeper.calls == []


def test_fetch_skips_when_sidecar_matches(server, cfg, tmp_path, sleeper):
    body = blob(50_000, 2)
    server.add("/f.parquet", Resource(body=body, last_modified=LM_A))
    dest = str(tmp_path / "f.parquet")
    Path(dest).write_bytes(body)
    Path(dest + ".meta.json").write_text(json.dumps(
        {"url": server.url("/f.parquet"), "size": 50000, "last_modified": LM_A}), encoding="utf-8")
    assert download.fetch(server.url("/f.parquet"), dest, cfg, sleep=sleeper) == "skipped"
    assert [r.method for r in server.requests] == ["HEAD"]
    assert Path(dest).read_bytes() == body
    assert_user_agent_everywhere(server)


@pytest.mark.parametrize("meta", [
    None,                                                     # dest exists, no sidecar
    {"size": 49999, "last_modified": LM_A},                   # sidecar size differs
])
def test_fetch_downloads_when_sidecar_missing_or_different(server, cfg, tmp_path, sleeper, meta):
    body = blob(50_000, 3)
    server.add("/f.parquet", Resource(body=body, last_modified=LM_A))
    dest = str(tmp_path / "f.parquet")
    Path(dest).write_bytes(b"stale")
    if meta is not None:
        Path(dest + ".meta.json").write_text(json.dumps(
            {"url": server.url("/f.parquet"), **meta}), encoding="utf-8")
    assert download.fetch(server.url("/f.parquet"), dest, cfg, sleep=sleeper) == "downloaded"
    assert Path(dest).read_bytes() == body
    assert sidecar(dest) == {"url": server.url("/f.parquet"), "size": 50000, "last_modified": LM_A}


def test_fetch_resumes_from_part_with_range_and_206(server, cfg, tmp_path, sleeper):
    body = blob(50_000, 4)
    server.add("/f.parquet", Resource(body=body, last_modified=LM_A))
    dest = str(tmp_path / "f.parquet")
    Path(dest + ".part").write_bytes(body[:20000])
    assert download.fetch(server.url("/f.parquet"), dest, cfg, sleep=sleeper) == "downloaded"
    gets = server.requests_for(method="GET")
    assert len(gets) == 1
    assert gets[0].headers.get("range") == "bytes=20000-"
    assert gets[0].status == 206
    assert gets[0].sent == 30000                  # only the missing tail travelled
    assert Path(dest).read_bytes() == body
    assert not Path(dest + ".part").exists()
    assert sidecar(dest) == {"url": server.url("/f.parquet"), "size": 50000, "last_modified": LM_A}
    assert_user_agent_everywhere(server)


@pytest.mark.parametrize("served, probed", [(900, 1000), (1100, 1000)])
def test_fetch_size_mismatch_raises_keeps_part_no_dest(server, cfg, tmp_path, sleeper, served, probed):
    # The GET answer is complete by its own Content-Length, but its size differs from the probe.
    body = blob(served, 5)
    server.add("/f.parquet", Resource(body=body, last_modified=LM_A, head_size=probed))
    dest = str(tmp_path / "f.parquet")
    with pytest.raises(download.DownloadError):
        download.fetch(server.url("/f.parquet"), dest, cfg, sleep=sleeper)
    assert not Path(dest).exists()
    assert not Path(dest + ".meta.json").exists()
    assert Path(dest + ".part").read_bytes() == body


def test_fetch_not_published_raises(server, cfg, tmp_path, sleeper):
    dest = str(tmp_path / "f.parquet")
    with pytest.raises(download.DownloadError, match="(?i)not published"):
        download.fetch(server.url(trip_path("2031-01")), dest, cfg, sleep=sleeper)
    assert [r.method for r in server.requests] == ["HEAD"]
    assert sleeper.calls == []
    assert not Path(dest).exists()
    assert not Path(dest + ".part").exists()
    assert not Path(dest + ".meta.json").exists()


@pytest.mark.parametrize("answer", [Status(403, "CloudFront"), Status(500, "AmazonS3")])
def test_fetch_probe_blocked_or_error_then_recovers(server, cfg, tmp_path, sleeper, answer):
    body = blob(50_000, 6)
    server.add("/f.parquet", Resource(body=body, last_modified=LM_A, head_script=[answer]))
    dest = str(tmp_path / "f.parquet")
    assert download.fetch(server.url("/f.parquet"), dest, cfg, sleep=sleeper) == "downloaded"
    assert Path(dest).read_bytes() == body
    assert sleeper.calls == [17]


@pytest.mark.parametrize("answer", [Status(403, "CloudFront"), Status(500, "AmazonS3")])
def test_fetch_probe_blocked_or_error_beyond_retries_raises(server, cfg, tmp_path, sleeper, answer):
    server.add("/f.parquet", Resource(body=blob(1000, 7), head_script=[answer, answer, answer]))
    dest = str(tmp_path / "f.parquet")
    with pytest.raises(download.DownloadError):
        download.fetch(server.url("/f.parquet"), dest, cfg, sleep=sleeper)
    assert len(server.requests_for(method="HEAD")) == 3     # first try + 2 retries
    assert server.requests_for(method="GET") == []
    assert sleeper.calls == [17, 17]
    assert not Path(dest).exists()


def test_fetch_get_blocked_then_recovers(server, cfg, tmp_path, sleeper):
    body = blob(50_000, 8)
    server.add("/f.parquet", Resource(body=body, last_modified=LM_A,
                                      get_script=[Status(403, "CloudFront")]))
    dest = str(tmp_path / "f.parquet")
    assert download.fetch(server.url("/f.parquet"), dest, cfg, sleep=sleeper) == "downloaded"
    assert Path(dest).read_bytes() == body
    assert sleeper.calls == [17]


def test_fetch_connection_dropped_mid_stream_is_retried_and_resumed(server, cfg, tmp_path, sleeper):
    # Note for the implementer: http.client's read(n) returns b"" on a premature close instead of
    # raising, so a short body must be detected by comparing against the answer's Content-Length.
    body = blob(50_000, 9)
    server.add("/f.parquet", Resource(body=body, last_modified=LM_A, get_script=[Drop(30000)]))
    dest = str(tmp_path / "f.parquet")
    assert download.fetch(server.url("/f.parquet"), dest, cfg, sleep=sleeper) == "downloaded"
    gets = server.requests_for(method="GET")
    assert len(gets) == 2
    assert "range" not in gets[0].headers
    rng = gets[1].headers.get("range")
    assert rng is not None and rng.startswith("bytes=") and rng.endswith("-")
    resumed_at = int(rng[len("bytes="):-1])
    assert 0 < resumed_at <= 30000
    assert gets[1].status == 206
    assert Path(dest).read_bytes() == body
    assert not Path(dest + ".part").exists()
    assert sidecar(dest) == {"url": server.url("/f.parquet"), "size": 50000, "last_modified": LM_A}
    assert sleeper.calls == [17]
    assert_user_agent_everywhere(server)


def test_fetch_connection_dropped_beyond_retries_raises_keeps_part(server, cfg, tmp_path, sleeper):
    body = blob(50_000, 10)
    server.add("/f.parquet", Resource(body=body, last_modified=LM_A,
                                      get_script=[Drop(5000), Drop(5000), Drop(5000)]))
    dest = str(tmp_path / "f.parquet")
    with pytest.raises(download.DownloadError):
        download.fetch(server.url("/f.parquet"), dest, cfg, sleep=sleeper)
    gets = server.requests_for(method="GET")
    assert len(gets) == 3                                   # first try + 2 retries
    assert all("range" in g.headers for g in gets[1:])
    assert sleeper.calls == [17, 17]
    assert not Path(dest).exists()
    assert not Path(dest + ".meta.json").exists()
    part = Path(dest + ".part")
    assert part.exists() and 0 < part.stat().st_size < 50000
    assert body.startswith(part.read_bytes())


@pytest.mark.parametrize("new_size", [45000, 40000])     # 40000: same size, only the date changed
def test_fetch_republished_file_downloads_afresh(server, cfg, tmp_path, sleeper, new_size):
    old = blob(40_000, 11)
    new = blob(new_size, 12)
    server.add("/f.parquet", Resource(body=new, last_modified=LM_B))
    dest = str(tmp_path / "f.parquet")
    Path(dest).write_bytes(old)
    Path(dest + ".meta.json").write_text(json.dumps(
        {"url": server.url("/f.parquet"), "size": 40000, "last_modified": LM_A}), encoding="utf-8")
    Path(dest + ".part").write_bytes(old[:10000])
    assert download.fetch(server.url("/f.parquet"), dest, cfg, sleep=sleeper) == "downloaded"
    gets = server.requests_for(method="GET")
    assert len(gets) == 1
    assert "range" not in gets[0].headers
    assert Path(dest).read_bytes() == new
    assert not Path(dest + ".part").exists()
    assert sidecar(dest) == {"url": server.url("/f.parquet"), "size": new_size, "last_modified": LM_B}


# --------------------------------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------------------------------

@pytest.fixture
def small_host(server, cfg):
    """known 2026-01, 2026-02 published, 2026-03 not; window 2, trend September from 2025."""
    cfg["source"]["known_published"] = "2026-01"
    cfg["period"] = {"window_months": 2, "trend_month": 9, "trend_first_year": 2025}
    bodies = {
        trip_path("2025-09"): blob(3000, 21),
        trip_path("2026-01"): blob(3100, 22),
        trip_path("2026-02"): blob(3200, 23),
        "/misc/taxi_zone_lookup.csv": b"LocationID,Borough,Zone,service_zone\n1,EWR,Newark Airport,EWR\n",
        "/misc/taxi_zones.zip": blob(2500, 24),
    }
    for path, body in bodies.items():
        server.add(path, Resource(body=body, last_modified=LM_A))
    return bodies


EXPECTED_FILES = {
    "fhvhv_tripdata_2025-09.parquet": "/trip-data/fhvhv_tripdata_2025-09.parquet",
    "fhvhv_tripdata_2026-01.parquet": "/trip-data/fhvhv_tripdata_2026-01.parquet",
    "fhvhv_tripdata_2026-02.parquet": "/trip-data/fhvhv_tripdata_2026-02.parquet",
    "taxi_zone_lookup.csv": "/misc/taxi_zone_lookup.csv",
    "taxi_zones.zip": "/misc/taxi_zones.zip",
}


def test_run_fetches_months_and_zone_files(server, cfg, small_host, tmp_path, sleeper):
    # raw/ is not in git, so on a fresh checkout it does not exist: run creates it.
    result = download.run(cfg, sleep=sleeper)
    assert result == {
        "latest": "2026-02",
        "months": ["2025-09", "2026-01", "2026-02"],
        "files": {
            "fhvhv_tripdata_2025-09.parquet": "downloaded",
            "fhvhv_tripdata_2026-01.parquet": "downloaded",
            "fhvhv_tripdata_2026-02.parquet": "downloaded",
            "taxi_zone_lookup.csv": "downloaded",
            "taxi_zones.zip": "downloaded",
        },
    }
    raw = tmp_path / "raw"
    assert sorted(p.name for p in raw.iterdir()) == [
        "fhvhv_tripdata_2025-09.parquet", "fhvhv_tripdata_2025-09.parquet.meta.json",
        "fhvhv_tripdata_2026-01.parquet", "fhvhv_tripdata_2026-01.parquet.meta.json",
        "fhvhv_tripdata_2026-02.parquet", "fhvhv_tripdata_2026-02.parquet.meta.json",
        "taxi_zone_lookup.csv", "taxi_zone_lookup.csv.meta.json",
        "taxi_zones.zip", "taxi_zones.zip.meta.json",
    ]
    for name, path in EXPECTED_FILES.items():
        assert (raw / name).read_bytes() == small_host[path]
    assert [r.path for r in server.requests_for(method="GET")] == [
        "/trip-data/fhvhv_tripdata_2025-09.parquet",
        "/trip-data/fhvhv_tripdata_2026-01.parquet",
        "/trip-data/fhvhv_tripdata_2026-02.parquet",
        "/misc/taxi_zone_lookup.csv",
        "/misc/taxi_zones.zip",
    ]
    # five files, a pause between each pair, nothing else slept
    assert sleeper.calls == [3, 3, 3, 3]
    assert_user_agent_everywhere(server)


def test_run_second_time_skips_everything(server, cfg, small_host, tmp_path, sleeper):
    download.run(cfg, sleep=sleeper)
    gets_before = len(server.requests_for(method="GET"))
    result = download.run(cfg, sleep=sleeper)
    assert result["latest"] == "2026-02"
    assert result["files"] == {
        "fhvhv_tripdata_2025-09.parquet": "skipped",
        "fhvhv_tripdata_2026-01.parquet": "skipped",
        "fhvhv_tripdata_2026-02.parquet": "skipped",
        "taxi_zone_lookup.csv": "skipped",
        "taxi_zones.zip": "skipped",
    }
    assert len(server.requests_for(method="GET")) == gets_before
