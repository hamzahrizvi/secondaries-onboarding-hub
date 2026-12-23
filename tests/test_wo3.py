"""WO-3: xlsx zip bomb, webhook pool, request ids, headers, idle sign-out, pause, two-person mapping, export,
monitoring, .env and ILPA headers."""
import hashlib
import http.server
import io
import json
import socket
import statistics
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import httpx
import openpyxl
import pytest

import hub.main as hm
from conftest import GOOD, HEAD, csv_bytes, live_server, load, upload
from hub import ingest
from hub.main import create_app, read_env


def types(c):
    return [e["type"] for e in c.get("/api/audit").json()]


def row(lp):
    return GOOD[:1] + [lp] + GOOD[2:]


# ---- A1: an .xlsx that unpacks to more than 50 MB ----
def xlsx_declaring(total: int) -> bytes:
    wb = openpyxl.Workbook()
    wb.active.append(HEAD)
    wb.active.append(GOOD)
    buf = io.BytesIO()
    wb.save(buf)
    out = io.BytesIO()
    with zipfile.ZipFile(buf) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item))
        zout.writestr("xl/padding.bin", b"\0" * total)  # deflates about 1000 to 1
    return out.getvalue()


def test_xlsx_that_unpacks_past_the_cap_is_413_and_audited(login):
    data = xlsx_declaring(51 * 1024 * 1024)
    assert len(data) < 80_000  # about 50 KB on disk
    c = login()
    r = upload(c, data, name="bomb.xlsx")
    assert r.status_code == 413 and "5 MB" in r.json()["detail"]  # WO-5: cap lowered from 50 MB
    r = upload(c, b"PK\x03\x04 not really a zip", name="broken.xlsx")
    assert r.status_code == 422 and "zip" in r.json()["detail"]
    assert types(c).count("upload_rejected") == 2
    assert upload(c, xlsx_declaring(1024), name="fine.xlsx").status_code == 201


# ---- A2: the webhook flood ----
class Dribbler:
    """A receiver that answers with a status line, then one header byte every 0.2 s, forever."""

    def __enter__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(200)
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        self.stop = threading.Event()
        threading.Thread(target=self.accept, daemon=True).start()
        return self

    def accept(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.drip, args=(conn,), daemon=True).start()

    def drip(self, conn):
        try:
            conn.recv(65536)
            conn.sendall(b"HTTP/1.1 200 OK\r\nX-Slow: ")
            while not self.stop.is_set():
                conn.sendall(b"a")
                time.sleep(0.2)
        except OSError:
            pass
        finally:
            conn.close()

    def __exit__(self, *a):
        self.stop.set()
        self.sock.close()


class Receiver:
    """A plain receiver that records each body it gets."""

    def __enter__(self):
        got = self.got = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.append(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()


def client(base, user, tenant, role):
    c = httpx.Client(base_url=base, timeout=10)
    assert c.post("/auth/dev-login", json={"user": user, "tenant": tenant, "role": role}).status_code == 200
    return c


def http_load(c, data, name, administrator="Test Admin"):
    j = c.post("/api/statements", files={"file": (name, data)}, data={"administrator": administrator}).json()
    if j["status"] == "needs_mapping":
        j = c.post(f"/api/statements/{j['id']}/mapping", json=j["suggestion"]).json()
    return j


@pytest.mark.parametrize("uploads", [20, 45])
def test_slow_hooks_of_one_tenant_hold_up_nobody(tmp_path, monkeypatch, uploads):
    """Real uvicorn, real sender: five receivers that dribble headers and a flood of uploads for acme. Globex's
    GET still answers fast, its own hook is sent, and every dribbling send is cut at the deadline."""
    monkeypatch.setattr(hm, "WEBHOOK_DEADLINE", 2.0)
    app = create_app(str(tmp_path / "flood.db"), dev_login=True, allow_private_webhooks=True)
    with Dribbler() as slow, Receiver() as fast, live_server(app) as base:
        a, b = client(base, "ana", "acme", "admin"), client(base, "bob", "globex", "admin")
        for i in range(5):
            assert a.post("/api/webhooks", json={"url": f"{slow.url}/h{i}"}).status_code == 201
        assert b.post("/api/webhooks", json={"url": f"{fast.url}/in"}).status_code == 201
        http_load(a, csv_bytes(row("LP 0")), "f0.csv")  # saves the mapping: the rest load straight away

        took = []

        def one(i):
            t = time.monotonic()
            r = a.post("/api/statements", files={"file": (f"f{i}.csv", csv_bytes(row(f"LP {i}")))},
                       data={"administrator": "Test Admin"})
            took.append(time.monotonic() - t)
            return r.status_code, r.json()["status"]

        start = time.monotonic()
        with ThreadPoolExecutor(10) as pool:
            flood = [pool.submit(one, i) for i in range(1, uploads + 1)]
            time.sleep(0.3)
            t = time.monotonic()
            assert b.get("/api/positions").status_code == 200
            waited = time.monotonic() - t
            j = http_load(b, csv_bytes(GOOD), "g.csv")
            results = [f.result() for f in flood]
        lasted = time.monotonic() - start
        assert results == [(201, "processed")] * uploads
        # nobody waited on a webhook: a send held inside an upload would cost each one the 2 s deadline; the slowest few
        # can pass 2 s on a busy box just queueing behind nine others for the lock, so the median is the measure
        assert statistics.median(took) < 2.0, sorted(took)
        # globex's GET against a baseline from the same flood: acme's own uploads take the same lock under the same
        # machine load, so a busy box raises both; waiting on a webhook would cost the 2 s deadline (caught above
        # for the uploads themselves)
        base = statistics.median(took)
        assert waited <= max(0.5, 3 * base), (waited, base)
        for _ in range(100):  # globex's hook goes out while acme's five are still dribbling
            if fast.got:
                break
            time.sleep(0.05)
        assert json.loads(fast.got[0])["statement_id"] == j["id"]
        t = time.monotonic()
        assert hm.wait_webhooks(app, 10)
        assert time.monotonic() - t < 2.0 + 1.5  # every dribbling send was cut at the 2 s deadline
        acme = [e["type"] for e in a.get("/api/audit").json()]
        assert acme.count("webhook_failed") + acme.count("webhook_skipped") == 5 * (uploads + 1)
        # each dribbling hook holds one send at a time, so at most one finished send per hook per deadline the flood
        # lasted; the rest of acme's events were skipped (a slow box stretches the flood, so it can be more than one)
        sends = 1 + int(lasted // 2.0)
        assert acme.count("webhook_sent") == 0 and acme.count("webhook_skipped") >= 5 * (uploads - sends), lasted
        assert "webhook_sent" in [e["type"] for e in b.get("/api/audit").json()]


def test_sender_cuts_a_dribbling_receiver_at_the_deadline(monkeypatch):
    monkeypatch.setattr(hm, "WEBHOOK_DEADLINE", 1.0)
    with Dribbler() as slow:
        t = time.monotonic()
        assert hm.make_sender(True)(slow.url + "/x", b"{}", {}) is False
        assert time.monotonic() - t < 2.0


# ---- B1, B2: request ids and headers ----
def test_request_id_on_responses_errors_and_audit(login):
    c = login()
    r = c.get("/api/positions", headers={"X-Request-ID": "trace-0001-abc"})
    assert r.headers["X-Request-ID"] == "trace-0001-abc"
    r = c.get("/api/positions", headers={"X-Request-ID": "bad id with spaces"})
    assert len(r.headers["X-Request-ID"]) == 32 and " " not in r.headers["X-Request-ID"]
    r = c.get("/api/statements/999")
    assert r.status_code == 404 and r.json() == {"detail": "Not found.", "request_id": r.headers["X-Request-ID"]}
    r = c.post("/api/exceptions/1/resolve", json={})
    assert r.status_code == 422 and r.json()["request_id"] == r.headers["X-Request-ID"]
    r = upload(c, csv_bytes(GOOD), name="rid.csv")
    rid = r.headers["X-Request-ID"]
    mine = [e for e in c.get("/api/audit").json() if e["request_id"] == rid]
    assert [e["type"] for e in mine] == ["upload", "mapping_suggested"]
    assert c.get("/api/audit/verify").json()["ok"] is True


def test_security_headers_and_static_files(login):
    c = login()
    for path in ("/", "/api/positions", "/static/app.js", "/static/app.css", "/nope"):
        h = c.get(path).headers
        assert "'unsafe-inline'" not in h["Content-Security-Policy"] and "script-src 'self'" in h["Content-Security-Policy"]
        assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY"
        assert h["Referrer-Policy"] == "no-referrer" and "camera=()" in h["Permissions-Policy"]
    assert c.get("/static/app.js").status_code == 200 and c.get("/static/app.css").status_code == 200
    page = c.get("/").text
    assert "<script>" not in page and "<style" not in page and " style=" not in page
    r = c.get("/docs")
    assert r.status_code == 200 and "cdn.jsdelivr.net" in r.headers["Content-Security-Policy"]


# ---- B3: idle sign-out ----
def test_idle_and_max_age_sign_out(login, monkeypatch):
    c = login()
    real = time.time
    monkeypatch.setattr(hm.time, "time", lambda: real() + 29 * 60)
    assert c.get("/api/positions").status_code == 200  # 29 minutes is fine, and resets the clock
    monkeypatch.setattr(hm.time, "time", lambda: real() + 60 * 60)
    r = c.get("/api/positions")
    assert r.status_code == 401 and "30 minutes" in r.json()["detail"]
    assert c.get("/auth/me").status_code == 401  # the session is gone
    monkeypatch.setattr(hm.time, "time", real)
    c = login()
    assert [e["payload"] for e in c.get("/api/audit").json() if e["type"] == "signed_out"] == [{"reason": "idle"}]
    monkeypatch.setattr(hm, "MAX_SESSION_SECONDS", 60)
    monkeypatch.setattr(hm.time, "time", lambda: real() + 120)
    assert "8 hours" in c.get("/api/positions").json()["detail"]


# ---- B4, B7: pause intake ----
def test_pause_intake_blocks_uploads_and_holds_webhooks(app, login):
    adm, ana, ro = login(user="ad", role="admin"), login(), login(user="ro", role="read_only")
    assert ro.get("/api/settings").json() == {"intake_paused": False, "two_person_mapping": False}
    assert ana.put("/api/settings", json={"intake_paused": True}).status_code == 403
    adm.post("/api/webhooks", json={"url": "https://acme.test/h"})
    waiting = upload(ana, csv_bytes(GOOD)).json()  # uploaded before the pause, mapped during it
    assert adm.put("/api/settings", json={"intake_paused": True}).json()["intake_paused"] is True
    r = upload(ana, csv_bytes(row("LP Two")), name="b.csv")
    assert r.status_code == 423 and "paused" in r.json()["detail"]
    assert ana.post(f"/api/statements/{waiting['id']}/mapping", json=waiting["suggestion"]).status_code == 423  # WO-5
    assert adm.put("/api/settings", json={"intake_paused": False}).status_code == 200
    assert ana.post(f"/api/statements/{waiting['id']}/mapping", json=waiting["suggestion"]).json()["status"] == "processed"
    assert hm.wait_webhooks(app) and len(app.state.sent) == 1
    assert json.loads(app.state.sent[0][1])["statement_id"] == waiting["id"]
    t = types(adm)
    for e in ("intake_paused", "upload_rejected", "intake_resumed", "webhook_sent"):  # held events: test_wo5
        assert e in t, e
    assert upload(ana, csv_bytes(row("LP Two")), name="b.csv").status_code == 201


# ---- B5: two people for mapping changes ----
def test_two_person_mapping_change(login):
    adm, ana, ben = login(user="ad", role="admin"), login(), login(user="ben")
    load(ana, csv_bytes(GOOD))  # off: one person, as before
    assert adm.put("/api/settings", json={"two_person_mapping": True}).status_code == 200
    first = load(ana, csv_bytes(row("LP New")), name="new.csv", administrator="New Admin")
    assert first["status"] == "awaiting_approval"  # WO-5: a first mapping waits for a second person too
    assert ben.post(f"/api/statements/{first['id']}/approve", json={}).json()["status"] == "processed"
    head2 = [h if h != "Paid In" else "Called" for h in HEAD]  # the administrator renamed a column
    s = upload(ana, csv_bytes(row("LP Two"), head=head2), name="c.csv").json()
    assert s["status"] == "needs_mapping"
    r = ana.post(f"/api/statements/{s['id']}/mapping", json=s["suggestion"]).json()
    assert r == {"id": s["id"], "status": "awaiting_approval", "positions": 0, "exceptions": 0, "duplicate_file": False}
    got = ana.get(f"/api/statements/{s['id']}").json()
    assert got["status"] == "awaiting_approval" and got["pending"]["submitted_by"] == "ana"
    assert ana.post(f"/api/statements/{s['id']}/approve", json={}).status_code == 403  # not the same person
    assert ben.post(f"/api/statements/{s['id']}/reject", json={"note": ""}).status_code == 422  # a reason is needed
    assert ben.post(f"/api/statements/{s['id']}/reject", json={"note": "Called is the period figure"}).json()["status"] == "needs_mapping"
    ana.post(f"/api/statements/{s['id']}/mapping", json=s["suggestion"])
    r = ben.post(f"/api/statements/{s['id']}/approve", json={"note": "checked against the PDF"})
    assert r.status_code == 200 and r.json()["status"] == "processed" and r.json()["positions"] == 1
    assert ben.post(f"/api/statements/{s['id']}/approve", json={}).status_code == 409
    entries = adm.get("/api/audit").json()
    ok = next(e for e in entries if e["type"] == "mapping_approved" and e["payload"]["statement_id"] == s["id"])["payload"]
    assert ok["submitted_by"] == "ana" and ok["approved_by"] == "ben" and ok["mapping"]["Called"] == "contributions"
    no = next(e for e in entries if e["type"] == "mapping_rejected")["payload"]
    assert no["submitted_by"] == "ana" and no["rejected_by"] == "ben"
    # the approved mapping is now the saved one: the next file with those headers loads straight away
    assert upload(ana, csv_bytes(row("LP Three"), head=head2), name="d.csv").json()["status"] == "processed"


# ---- B6: audit export ----
def test_audit_export_zip(login):
    adm = login(user="ad", role="admin")
    login(user="bob", tenant="globex")
    load(adm, csv_bytes(GOOD))
    assert login().get("/api/audit/export").status_code == 403
    r = adm.get("/api/audit/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(z.namelist()) == ["audit.jsonl", "manifest.txt", "verify.json"]
    lines = [json.loads(x) for x in z.read("audit.jsonl").decode().splitlines()]
    assert lines and all(e["actor"] != "user:bob" for e in lines) and lines[-1]["type"] == "audit_exported"
    assert json.loads(z.read("verify.json"))["ok"] is True
    for line in z.read("manifest.txt").decode().splitlines():
        digest, name = line.split("  ")
        assert hashlib.sha256(z.read(name)).hexdigest() == digest


# ---- C: monitoring ----
def test_monitoring_figures(login):
    c = login()
    load(c, csv_bytes(GOOD, row("LP Bad")[:3] + ["XYZ"] + GOOD[4:]))  # one row breaks R4
    load(c, csv_bytes(row("LP Two")), name="b.csv")  # saved mapping: straight through
    m = c.get("/api/monitoring").json()
    assert m["processed"] == 2 and m["straight_through"] == 1 and m["straight_through_rate"] == 0.5
    assert m["exceptions_by_administrator"] == [{"administrator": "Test Admin", "total": 1, "open": 1}]
    assert m["rules"] == [{"rule": "R4_currency", "rows": 1}] and m["median_seconds"] is not None


# ---- C2: .env and ILPA headers ----
def test_read_env(tmp_path):
    (tmp_path / ".env").write_text('# note\nexport LLM_MODEL="m-1"\nLLM_BASE_URL=https://x.test/v1\nnot a line\n', encoding="utf-8")
    env = read_env(tmp_path / ".env")
    assert env == {"LLM_MODEL": "m-1", "LLM_BASE_URL": "https://x.test/v1"}
    assert (env | {"LLM_MODEL": "set-already"})["LLM_MODEL"] == "set-already"  # how the served app merges it
    assert read_env(tmp_path / "missing") == {}


def test_ilpa_capital_account_headers():
    h = ["Fund", "Investor", "Period End", "Currency", "Total Commitment", "Paid-in Capital", "Distributions (ITD)",
         "Ending Capital Balance", "Remaining Unfunded Commitment", "Beginning Capital Balance",
         "Capital Contributions (QTD)", "Capital Distributions (QTD)", "Total Net Income/(Loss)", "Recallable Distributions"]
    m = ingest.heuristic_suggest(h, [])["mapping"]
    assert list(m.values()) == ["fund_name", "lp_name", "as_of_date", "currency", "commitment", "contributions",
                                "distributions", "nav", "unfunded", "opening_nav", "period_contributions",
                                "period_distributions", "period_gains", "recallable_distributions"]
