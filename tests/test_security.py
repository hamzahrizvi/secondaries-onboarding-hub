"""Regression tests for the WO-1b security review (one or more per item)."""
import io
import json
import re
import sqlite3
import threading
import time
import tracemalloc
import zipfile

import openpyxl
import pytest
from fastapi.testclient import TestClient

import hub.main as hm
from conftest import GOOD, HEAD, csv_bytes, load, upload
from hub import ingest
from hub.main import create_app
from hub.oidc import OIDC, pick_role


def audit_types(c):
    return [e["type"] for e in c.get("/api/audit").json()]


# 1. xlsx memory bomb and row cap
def xlsx_with_dimension(rows, ref, empty_rows_to=0):
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    out = io.BytesIO()
    with zipfile.ZipFile(buf) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = re.sub(rb'<dimension ref="[^"]*" ?/>', f'<dimension ref="{ref}"/>'.encode(), data)
                pad = "".join(f'<row r="{i}"/>' for i in range(len(rows) + 1, empty_rows_to + 1)).encode()
                data = data.replace(b"</sheetData>", pad + b"</sheetData>")
            zout.writestr(item, data)
    return out.getvalue()


def test_xlsx_dimension_bomb_is_ignored():
    data = xlsx_with_dimension([HEAD, GOOD], "A1:XFD2000", empty_rows_to=2000)
    assert len(data) < 20_000  # about 10 KB on disk; the old reader built 2000 x 16,384 cells from it
    tracemalloc.start()
    headers, rows = ingest.read_table(data, "bomb.xlsx")
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert headers == HEAD and len(rows) == 1 and len(rows[0][1]) == len(HEAD)
    assert peak < 20 * 1024 * 1024, peak


def test_row_cap_is_422_and_audited(login, monkeypatch):
    monkeypatch.setattr(ingest, "MAX_ROWS", 5)
    c = login()
    r = upload(c, csv_bytes(*[GOOD] * 10))
    assert r.status_code == 422 and "more than 5 rows" in r.json()["detail"]
    r = upload(c, xlsx_with_dimension([HEAD] + [GOOD] * 10, "A1:M11"), name="big.xlsx")
    assert r.status_code == 422 and "more than 5 rows" in r.json()["detail"]
    assert audit_types(c).count("upload_rejected") == 2


# 2. webhooks: lock released, total deadline, cap of 5
def test_webhook_sent_after_lock_released(app, login):
    seen = []
    app.state.webhook_sender = lambda url, body, headers: seen.append(app.state.lock.locked())
    c = login(role="admin")
    c.post("/api/webhooks", json={"url": "https://acme.test/h"})
    load(c, csv_bytes(GOOD))
    assert seen == [False]


def test_slow_webhook_has_total_deadline_and_does_not_block_others(app, login, monkeypatch):
    monkeypatch.setattr(hm, "WEBHOOK_DEADLINE", 0.5)
    app.state.webhook_sender = lambda url, body, headers: time.sleep(3)
    a = login(role="admin")
    b = login(user="bob", tenant="globex")
    a.post("/api/webhooks", json={"url": "https://acme.test/h"})
    done = {}

    def slow_upload():
        t = time.monotonic()
        done["r"] = load(a, csv_bytes(GOOD))
        done["t"] = time.monotonic() - t

    th = threading.Thread(target=slow_upload)
    th.start()
    time.sleep(0.2)
    t = time.monotonic()
    assert b.get("/api/positions").status_code == 200
    assert time.monotonic() - t < 0.3  # other tenant not stuck behind the webhook
    th.join()
    assert done["r"]["positions"] == 1 and done["t"] < 2.0
    assert "webhook_failed" in audit_types(a)


def test_webhook_cap(login):
    c = login(role="admin")
    for i in range(5):
        assert c.post("/api/webhooks", json={"url": f"https://acme{i}.test/h"}).status_code == 201
    r = c.post("/api/webhooks", json={"url": "https://acme9.test/h"})
    assert r.status_code == 422 and "at most 5" in r.json()["detail"]


# 3. SSRF
@pytest.mark.parametrize("url", ["http://127.0.0.1/x", "http://localhost:8020/x", "http://10.1.2.3/", "https://192.168.0.1/",
                                 "http://169.254.169.254/latest", "http://[::1]/", "http://[::ffff:127.0.0.1]/", "http://0.0.0.0/",
                                 "http://100.64.0.1/", "http://240.0.0.1/"])
def test_webhook_to_non_global_address_refused(login, url):
    r = login(role="admin").post("/api/webhooks", json={"url": url})
    assert r.status_code == 422 and "public address" in r.json()["detail"]


def test_public_literal_ip_accepted_and_private_allowed_only_when_asked(tmp_path, login):
    assert login(role="admin").post("/api/webhooks", json={"url": "https://8.8.8.8/hook"}).status_code == 201
    app = create_app(str(tmp_path / "p.db"), dev_login=True, allow_private_webhooks=True)
    c = TestClient(app)
    c.post("/auth/dev-login", json={"user": "a", "tenant": "t", "role": "admin"})
    assert c.post("/api/webhooks", json={"url": "http://127.0.0.1:9000/h"}).status_code == 201


def test_sender_rechecks_address_at_send_time(monkeypatch):
    called = []
    monkeypatch.setattr(hm.httpx, "post", lambda *a, **k: called.append(a))
    assert hm.make_sender(False)("http://127.0.0.1:9/h", b"{}", {}) is False
    assert hm.make_sender(False)("https://unresolvable.invalid/h", b"{}", {}) is False
    assert called == []


# 4. audit tail deletion stays detectable after the next write
def test_deleted_tail_stays_detected_after_next_write(login, tmp_path):
    c = login()
    load(c, csv_bytes(GOOD))
    con = sqlite3.connect(tmp_path / "hub.db")
    last = con.execute("SELECT max(id) FROM audit").fetchone()[0]
    con.execute("DELETE FROM audit WHERE id = ?", (last,))
    con.commit()
    upload(c, csv_bytes(GOOD))  # writes a duplicate_file entry after the hole
    v = login(role="admin").get("/api/audit/verify").json()
    assert v["ok"] is False and v["broken_at"] == last


# 5. roles claim
def test_roles_claim_matched_exactly():
    assert pick_role("sysadmin-readers") == "read_only"
    assert pick_role("admin") == "admin"
    assert pick_role(["readers", "analyst", "admin"]) == "admin"
    assert pick_role(["analyst"]) == "analyst"
    assert pick_role(None) == "read_only" and pick_role({"admin": 1}) == "read_only"


# 6. startup configuration
OIDC_ENV = {"OIDC_ISSUER": "https://idp.test", "OIDC_CLIENT_ID": "hub", "OIDC_CLIENT_SECRET": "s"}


def test_oidc_needs_tenant_claim_and_excludes_dev_login(tmp_path, monkeypatch):
    for k, v in OIDC_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("OIDC_TENANT_CLAIM", raising=False)
    with pytest.raises(RuntimeError, match="OIDC_TENANT_CLAIM"):
        create_app(str(tmp_path / "a.db"))
    monkeypatch.setenv("OIDC_TENANT_CLAIM", "client_id")
    with pytest.raises(RuntimeError, match="both"):
        create_app(str(tmp_path / "b.db"), dev_login=True)
    assert create_app(str(tmp_path / "c.db")).state is not None
    monkeypatch.delenv("OIDC_CLIENT_SECRET")
    with pytest.raises(RuntimeError, match="all of"):
        create_app(str(tmp_path / "d.db"))


def test_discovery_issuer_must_match(monkeypatch):
    class R:
        def raise_for_status(self):
            return self

        def json(self):
            return {"issuer": "https://evil.test", "jwks_uri": "https://idp.test/jwks"}
    monkeypatch.setattr("hub.oidc.httpx.get", lambda *a, **k: R())
    with pytest.raises(ValueError, match="issuer"):
        OIDC("https://idp.test", "hub", "s", "tid", None).conf()


def test_session_secret_required_only_for_served_app(tmp_path, monkeypatch):
    monkeypatch.delenv("HUB_SESSION_SECRET", raising=False)
    with TestClient(create_app(str(tmp_path / "a.db"))) as c:  # contract: create_app gives a working app
        assert c.get("/auth/config").json() == {"dev_login": False, "sso": False}
    with pytest.raises(RuntimeError, match="HUB_SESSION_SECRET"):  # how the module-level app is built
        with TestClient(create_app(str(tmp_path / "b.db"), require_secret=True)):
            pass
    with TestClient(create_app(str(tmp_path / "c.db"), dev_login=True, require_secret=True)) as c:
        assert c.get("/auth/config").status_code == 200
    monkeypatch.setenv("HUB_SESSION_SECRET", "x" * 32)
    with TestClient(create_app(str(tmp_path / "d.db"), require_secret=True)) as c:
        assert c.get("/auth/config").status_code == 200


def test_secure_cookie_by_default(tmp_path, monkeypatch):
    https_only = lambda a: next(m.kwargs["https_only"] for m in a.user_middleware if m.cls.__name__ == "SessionMiddleware")
    monkeypatch.delenv("HUB_HTTPS_ONLY", raising=False)
    assert https_only(create_app(str(tmp_path / "a.db"))) is True
    monkeypatch.setenv("HUB_HTTPS_ONLY", "0")
    assert https_only(create_app(str(tmp_path / "b.db"))) is True  # cannot be turned off without dev login
    assert https_only(create_app(str(tmp_path / "c.db"), dev_login=True)) is False


# 7. small ones
def test_huge_csv_field_is_422(login):
    c = login()
    r = upload(c, b"Fund,Investor\n" + b'"' + b"x" * 200_000 + b'",y\n')
    assert r.status_code == 422 and "csv" in r.json()["detail"].lower()


def test_webhook_url_audited_as_origin_only(app, login):
    c = login(role="admin")
    h = c.post("/api/webhooks", json={"url": "https://hooks.acme.test/in/abc?token=SECRET123"}).json()
    assert h["url"].endswith("token=SECRET123")  # the API still returns what was registered
    load(c, csv_bytes(GOOD))
    c.delete(f"/api/webhooks/{h['id']}")
    entries = c.get("/api/audit").json()
    assert "SECRET123" not in json.dumps(entries) and "/in/abc" not in json.dumps(entries)
    hook_entries = [e for e in entries if e["type"].startswith("webhook_")]
    assert {e["type"] for e in hook_entries} == {"webhook_created", "webhook_sent", "webhook_deleted"}
    assert all(e["payload"]["url"] == "https://hooks.acme.test" for e in hook_entries)


def test_verify_global_count_only_for_admin(login):
    a = login(tenant="acme")
    login(user="bob", tenant="globex")
    login(user="cy", tenant="globex")
    own = len(a.get("/api/audit").json())
    v = a.get("/api/audit/verify").json()
    assert v == {"ok": True, "events": own, "broken_at": None}
    assert login(user="ad", tenant="acme", role="admin").get("/api/audit/verify").json()["events"] == own + 3


def test_rejected_uploads_and_logout_are_audited(login):
    c = login()
    assert upload(c, b"x", name="a.pdf").status_code == 415
    assert upload(c, b"a" * (5 * 1024 * 1024 + 1)).status_code == 413
    assert c.post("/api/statements", files={"file": ("s.csv", b"a\n1\n")}).status_code == 422
    rejected = [e["payload"] for e in c.get("/api/audit").json() if e["type"] == "upload_rejected"]
    assert [p["status"] for p in rejected] == [415, 413, 422]
    c.post("/auth/logout")
    assert "logout" in audit_types(login())
