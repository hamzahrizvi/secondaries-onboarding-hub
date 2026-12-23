import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SAMPLES = ROOT / "samples"

from hub.main import create_app, wait_webhooks  # noqa: E402

HEAD = ["Fund", "Investor", "Date", "Ccy", "Commitment", "Paid In", "Distributions", "NAV", "Unfunded",
        "Opening NAV", "Period Contributions", "Period Distributions", "Period Gains"]
GOOD = ["Fund A", "LP One", "2026-03-31", "USD", "1000", "600", "100", "550", "400", "500", "60", "10", "0"]


def csv_bytes(*rows, head=HEAD) -> bytes:
    return ("\n".join(",".join(f'"{c}"' for c in r) for r in [head, *rows]) + "\n").encode()


@pytest.fixture
def app(tmp_path):
    a = create_app(str(tmp_path / "hub.db"), dev_login=True)
    a.state.sent = []
    a.state.webhook_sender = lambda url, body, headers: a.state.sent.append((url, body, headers))
    return a


@pytest.fixture
def login(app):
    def _login(user="ana", tenant="acme", role="analyst"):
        c = TestClient(app)
        assert c.post("/auth/dev-login", json={"user": user, "tenant": tenant, "role": role}).status_code == 200
        return c
    return _login


def upload(c, data: bytes, name="s.csv", administrator="Test Admin"):
    return c.post("/api/statements", files={"file": (name, data)}, data={"administrator": administrator})


def load(c, data: bytes, name="s.csv", administrator="Test Admin"):
    """Upload and, if asked, confirm the suggested mapping. Returns the processed response JSON."""
    r = upload(c, data, name, administrator)
    assert r.status_code in (200, 201), r.text
    j = r.json()
    if j["status"] == "needs_mapping":
        r = c.post(f"/api/statements/{j['id']}/mapping", json=j["suggestion"])
        assert r.status_code == 200, r.text
        j = r.json()
    assert wait_webhooks(c.app)  # sends run on their own pool after the response
    return j


from contextlib import contextmanager  # noqa: E402
import socket  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

import uvicorn  # noqa: E402


def slowest(call, n: int = 10) -> float:
    """The slowest of n timed calls. Timing tests compare against this baseline, taken in the same test on the
    same machine, so a busy machine raises the bar for both and only a real slowdown fails."""
    worst = 0.0
    for _ in range(n):
        t = time.perf_counter()
        call()
        worst = max(worst, time.perf_counter() - t)
    return worst


@contextmanager
def live_server(asgi_app):
    """Run an ASGI app on a free 127.0.0.1 port in a thread; yields its base URL."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(asgi_app, log_level="warning", lifespan="off"))
    th = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    th.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    finally:
        server.should_exit = True
        th.join(5)
        sock.close()
