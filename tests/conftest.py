"""Shared test fixtures: a scripted local HTTP server that stands in for the TLC data host.

The real host is never contacted: every URL in the test config points at 127.0.0.1, and a guard
refuses any outgoing connection to another address.

How the fake host answers (mirrors what was measured on the real one):
- a known path: HEAD -> 200 with Content-Length, Last-Modified, `Server: AmazonS3`;
  GET -> 200 with the whole body, or 206 with the tail when the request has `Range: bytes=N-`;
- an unknown path -> 403 with `Server: AmazonS3` ("not published yet").
Each resource can queue one-off answers per method (`head_script` / `get_script`), consumed in order:
`Status(code, server)`, `Drop(after)` (send the headers of a normal answer, `after` body bytes, then close
the connection), `Delay(seconds)` (wait, then answer normally).
Every request is recorded with its method, path, headers (names lower-cased), the status sent back and
how many body bytes were sent.
"""
import re
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@dataclass
class Status:
    """Answer with this status code, an empty body and (if given) this `Server` header."""
    code: int
    server: str | None = None


@dataclass
class Drop:
    """Start a normal answer, send `after` body bytes, then close the connection."""
    after: int


@dataclass
class Delay:
    """Wait `seconds`, then answer normally (used to trigger the client timeout)."""
    seconds: float


@dataclass
class Resource:
    body: bytes
    last_modified: str = "Tue, 14 Oct 2025 18:03:07 GMT"
    server: str = "AmazonS3"
    head_size: int | None = None          # Content-Length sent on HEAD; None -> len(body)
    lowercase_headers: bool = False       # send header names in lower case
    head_script: list = field(default_factory=list)
    get_script: list = field(default_factory=list)


@dataclass
class Request:
    method: str
    path: str
    headers: dict                         # lower-cased name -> value
    status: int | None = None
    sent: int = 0                         # body bytes sent


class _HTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False

    def handle_error(self, request, client_address):
        # A client that timed out or a connection dropped on purpose: not a test failure.
        pass


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    host = None                           # the ScriptedServer, set on a subclass

    def log_message(self, format, *args):
        pass

    def do_HEAD(self):
        self._serve(head=True)

    def do_GET(self):
        self._serve(head=False)

    def _header(self, res, name, value):
        self.send_header(name.lower() if res is not None and res.lowercase_headers else name, str(value))

    def _start(self, rec, res, code, headers):
        # send_response_only: no automatic `Server: BaseHTTP/...` header, the script decides it.
        self.send_response_only(code)
        for name, value in headers:
            self._header(res, name, value)
        self.end_headers()
        rec.status = code

    def _serve(self, head):
        rec = Request(self.command, self.path, {k.lower(): v for k, v in self.headers.items()})
        with self.host.lock:
            self.host.requests.append(rec)
        res = self.host.routes.get(self.path)
        if res is None:
            self._start(rec, None, 403, [("Server", "AmazonS3"), ("Content-Length", 0)])
            return
        script = res.head_script if head else res.get_script
        action = script.pop(0) if script else None
        # Dispatch on the class name, not isinstance: pytest imports this file as `conftest`, the test
        # module as `tests.conftest`, so the same class exists twice.
        kind = type(action).__name__
        if kind == "Delay":
            time.sleep(action.seconds)
            action, kind = None, "NoneType"
        if kind == "Status":
            headers = [("Content-Length", 0)]
            if action.server is not None:
                headers.insert(0, ("Server", action.server))
            self._start(rec, res, action.code, headers)
            return
        if head:
            size = res.head_size if res.head_size is not None else len(res.body)
            self._start(rec, res, 200, [
                ("Server", res.server),
                ("Content-Type", "application/octet-stream"),
                ("Content-Length", size),
                ("Last-Modified", res.last_modified),
                ("Accept-Ranges", "bytes"),
            ])
            return
        self._get(rec, res, action.after if kind == "Drop" else None)

    def _get(self, rec, res, drop_after):
        body = res.body
        total = len(body)
        common = [("Server", res.server), ("Content-Type", "application/octet-stream"),
                  ("Last-Modified", res.last_modified), ("Accept-Ranges", "bytes")]
        rng = rec.headers.get("range")
        if rng is not None:
            m = re.fullmatch(r"bytes=(\d+)-", rng.strip())
            start = int(m.group(1)) if m else total
            if start >= total:
                self._start(rec, res, 416, common + [("Content-Range", f"bytes */{total}"),
                                                     ("Content-Length", 0)])
                return
            payload = body[start:]
            self._start(rec, res, 206, common + [("Content-Range", f"bytes {start}-{total - 1}/{total}"),
                                                 ("Content-Length", len(payload))])
        else:
            payload = body
            self._start(rec, res, 200, common + [("Content-Length", total)])
        if drop_after is not None:
            payload = payload[:drop_after]
        self.wfile.write(payload)
        self.wfile.flush()
        rec.sent = len(payload)
        self.close_connection = True


class ScriptedServer:
    def __init__(self):
        self.routes: dict[str, Resource] = {}
        self.requests: list[Request] = []
        self.lock = threading.Lock()
        handler = type("Handler", (_Handler,), {"host": self})
        self._httpd = _HTTPServer(("127.0.0.1", 0), handler)
        self.base = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, kwargs={"poll_interval": 0.05},
                                        daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._httpd.shutdown()
        self._httpd.server_close()

    def url(self, path: str) -> str:
        return self.base + path

    def add(self, path: str, resource: Resource) -> Resource:
        self.routes[path] = resource
        return resource

    def requests_for(self, path: str | None = None, method: str | None = None) -> list[Request]:
        return [r for r in self.requests
                if (path is None or r.path == path) and (method is None or r.method == method)]


class SleepRecorder:
    """Stands in for time.sleep: records the pause lengths, never sleeps."""

    def __init__(self):
        self.calls: list = []

    def __call__(self, seconds):
        self.calls.append(seconds)


@pytest.fixture
def server():
    s = ScriptedServer()
    s.start()
    yield s
    s.stop()


@pytest.fixture
def sleeper():
    return SleepRecorder()


@pytest.fixture
def free_port():
    """A local port with nothing listening on it (connection refused)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


@pytest.fixture(autouse=True)
def _local_network_only(monkeypatch):
    """No proxies, and no connection to anything but this machine."""
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    real = socket.create_connection

    def guarded(address, *args, **kwargs):
        if address[0] not in _LOOPBACK:
            raise OSError(f"test guard: no network access to {address[0]}")
        return real(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", guarded)
