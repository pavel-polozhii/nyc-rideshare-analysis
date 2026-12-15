"""Finds which monthly trip files TLC has published and fetches the needed ones (docs/download.md)."""
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from src import settings


class DownloadError(Exception):
    """Any download failure; the CLI prints it and exits non-zero."""


class _Retry(Exception):
    """A block, a network error or a broken stream: wait and try again."""


@dataclass
class Probe:
    state: str                 # "published" | "not_published" | "blocked" | "error"
    size: int | None
    last_modified: str | None


def _request(url, cfg, method="GET", extra=None):
    headers = {"User-Agent": cfg["source"]["user_agent"], **(extra or {})}
    return urllib.request.Request(url, headers=headers, method=method)


def _state_of_403(headers, cfg) -> str:
    server = headers.get("Server")
    if server == cfg["download"]["not_published_server"]:
        return "not_published"
    if server == cfg["download"]["blocked_server"]:
        return "blocked"
    return "error"


def probe(url, cfg) -> Probe:
    """One HEAD request; no answer is "error", never "not published"."""
    try:
        with urllib.request.urlopen(_request(url, cfg, "HEAD"), timeout=cfg["download"]["timeout_s"]) as r:
            size = r.headers.get("Content-Length")
            return Probe("published", int(size) if size is not None else None, r.headers.get("Last-Modified"))
    except urllib.error.HTTPError as e:
        state = _state_of_403(e.headers, cfg) if e.code == 403 else "error"
        return Probe(state, None, None)
    except (OSError, http.client.HTTPException, ValueError):
        return Probe("error", None, None)


def _with_retries(attempt, cfg, sleep):
    """Run `attempt()`; on _Retry wait `retry_pause_s` and run it again, at most `retries` times."""
    retries = cfg["download"]["retries"]
    for n in range(retries + 1):
        try:
            return attempt()
        except _Retry as e:
            if n == retries:
                raise DownloadError(f"{e} (gave up after {retries} retries)") from e
            sleep(cfg["download"]["retry_pause_s"])


def next_month(month: str) -> str:
    year, number = map(int, month.split("-"))
    return f"{year + number // 12}-{number % 12 + 1:02d}"


def _settled_probe(month, cfg, probe_fn) -> Probe:
    p = probe_fn(cfg["source"]["trip_url"].format(month=month), cfg)
    if p.state in ("blocked", "error"):
        raise _Retry(f"{month}: host answered {p.state}")
    return p


def probe_month(month, cfg, probe_fn=probe, sleep=time.sleep) -> Probe:
    """Probe one month's trip file; `blocked`/`error` are retried by the retry rule, then DownloadError."""
    return _with_retries(lambda: _settled_probe(month, cfg, probe_fn), cfg, sleep)


def latest_published(cfg, probe_fn=probe, sleep=time.sleep) -> str:
    month, last = cfg["source"]["known_published"], None
    while True:
        p = probe_month(month, cfg, probe_fn, sleep)
        if p.state == "published":
            last, month = month, next_month(month)
        elif last is None:
            raise DownloadError(f"{month} is not published, but config says it is")
        else:
            return last


def needed_months(latest, cfg) -> list[str]:
    period = cfg["period"]
    year, number = map(int, latest.split("-"))
    index = year * 12 + number - 1
    window = {f"{i // 12}-{i % 12 + 1:02d}" for i in range(index - period["window_months"] + 1, index + 1)}
    trend = {f"{y}-{period['trend_month']:02d}" for y in range(period["trend_first_year"], year + 1)}
    return sorted(window | {m for m in trend if m <= latest})


def _sidecar_path(dest) -> Path:
    return Path(dest + ".meta.json")


def _read_sidecar(dest):
    try:
        return json.loads(_sidecar_path(dest).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _is_current(dest, p: Probe, meta) -> bool:
    return Path(dest).exists() and meta is not None and (meta.get("size"), meta.get("last_modified")) == (
        p.size, p.last_modified)


def _discard_if_republished(dest, p: Probe, meta):
    """The sidecar describes another version of the file: drop the file, its sidecar and any .part."""
    if meta is not None and (meta.get("size"), meta.get("last_modified")) != (p.size, p.last_modified):
        for path in (Path(dest), Path(dest + ".part"), _sidecar_path(dest)):
            path.unlink(missing_ok=True)


def _stream_into(url, part: Path, size, cfg):
    """Append the missing tail of the file to `part`; _Retry when the stream breaks or ends early."""
    start = part.stat().st_size if part.exists() else 0
    if start > size:
        part.unlink()
        start = 0
    if start == size:
        return
    extra = {"Range": f"bytes={start}-"} if start else None
    try:
        with urllib.request.urlopen(_request(url, cfg, "GET", extra), timeout=cfg["download"]["timeout_s"]) as r:
            mode = "ab" if start and r.status == 206 else "wb"      # a server that ignores Range sends it all
            expected, received = r.headers.get("Content-Length"), 0
            with open(part, mode) as f:
                while chunk := r.read(cfg["download"]["chunk_bytes"]):
                    f.write(chunk)
                    received += len(chunk)
    except (OSError, http.client.HTTPException) as e:
        raise _Retry(f"{url}: {e}") from e
    if expected is not None and received != int(expected):      # http.client returns b"" on a dropped link
        raise _Retry(f"{url}: connection closed after {received} of {expected} bytes")


def _finish(dest, part: Path, p: Probe, url):
    if part.stat().st_size != p.size:
        raise DownloadError(f"{url}: got {part.stat().st_size} bytes, host announced {p.size}")
    os.replace(part, dest)
    _sidecar_path(dest).write_text(
        json.dumps({"url": url, "size": p.size, "last_modified": p.last_modified}), encoding="utf-8")


def _fetch_once(url, dest, cfg) -> str:
    p = probe(url, cfg)
    if p.state == "not_published":
        raise DownloadError(f"{url}: not published")
    if p.state != "published":
        raise _Retry(f"{url}: host answered {p.state}")
    meta = _read_sidecar(dest)
    if _is_current(dest, p, meta):
        return "skipped"
    _discard_if_republished(dest, p, meta)
    part = Path(dest + ".part")
    _stream_into(url, part, p.size, cfg)
    _finish(dest, part, p, url)
    return "downloaded"


def fetch(url, dest, cfg, sleep=time.sleep) -> str:
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    return _with_retries(lambda: _fetch_once(url, dest, cfg), cfg, sleep)


def targets(months, cfg) -> list[tuple[str, Path]]:
    """(url, destination) of every file the analysis needs, named after the file in the URL."""
    source = cfg["source"]
    raw = settings.REPO_ROOT / cfg["download"]["raw_dir"]
    urls = [source["trip_url"].format(month=m) for m in months] + [
        source["zone_lookup_url"], source["zone_shapes_url"]]
    return [(u, raw / Path(urlparse(u).path).name) for u in urls]


def run(cfg, sleep=time.sleep) -> dict:
    latest = latest_published(cfg, sleep=sleep)
    months = needed_months(latest, cfg)
    files = {}
    for i, (url, dest) in enumerate(targets(months, cfg)):
        if i:
            sleep(cfg["download"]["pause_between_files_s"])
        files[dest.name] = fetch(url, str(dest), cfg, sleep=sleep)
    return {"latest": latest, "months": months, "files": files}


def main() -> int:
    try:
        result = run(settings.load())
    except DownloadError as e:
        print(f"download failed: {e}", file=sys.stderr)
        return 1
    counts = {s: list(result["files"].values()).count(s) for s in ("downloaded", "skipped")}
    print(f"latest {result['latest']}: {len(result['months'])} months, "
          f"{counts['downloaded']} downloaded, {counts['skipped']} skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
