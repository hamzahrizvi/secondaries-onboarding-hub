"""WO-5: Security's final findings. Each test fails on 78ea38c."""
import io
import json
import threading
import time
import zipfile

import httpx
import openpyxl

import hub.main as hm
from conftest import GOOD, HEAD, csv_bytes, live_server, load, slowest, upload
from hub import ingest
from hub.main import create_app


def types(c):
    return [e["type"] for e in c.get("/api/audit").json()]


def row(lp):
    return GOOD[:1] + [lp] + GOOD[2:]


def declared(data: bytes) -> int:
    return sum(i.file_size for i in zipfile.ZipFile(io.BytesIO(data)).infolist())


def xlsx_rows(n: int, tag: str = "A") -> bytes:
    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet()
    ws.append(HEAD)
    for i in range(n):
        ws.append(row(f"Limited Partner {tag}{i:06d}"))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def near_cap(tag: str = "A") -> bytes:
    """A real statement-shaped .xlsx whose members unpack to just under 5 MB."""
    per_row = (declared(xlsx_rows(2000)) - declared(xlsx_rows(1000))) / 1000
    n = int((hm.MAX_UNZIPPED - declared(xlsx_rows(0)) - 50_000) / per_row)
    data = xlsx_rows(n, tag)
    assert 0.97 * hm.MAX_UNZIPPED < declared(data) <= hm.MAX_UNZIPPED
    return data


# ---- 1. 5 MB cap; never parse inside the lock ----
def test_xlsx_cap_is_5_mb_and_said_in_the_413(login):
    c = login()
    wb = openpyxl.Workbook()
    wb.active.append(HEAD)
    wb.active.append(GOOD)
    buf, out = io.BytesIO(), io.BytesIO()
    wb.save(buf)
    with zipfile.ZipFile(buf) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item))
        zout.writestr("xl/padding.bin", b"\0" * (5 * 1024 * 1024))  # with the workbook itself: just over 5 MB
    r = upload(c, out.getvalue(), name="over.xlsx")
    assert r.status_code == 413 and "5 MB" in r.json()["detail"]


def test_near_cap_xlsx_parses_fast_and_never_blocks_another_client(tmp_path):
    data, other = near_cap(), near_cap("B")

    def plain():  # the least any reader must do: openpyxl's own read-only pass over every row
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        ws.reset_dimensions()
        sum(1 for _ in ws.iter_rows(values_only=True))
        wb.close()
    base = slowest(plain, n=1)
    t = time.perf_counter()
    headers, rows = ingest.read_table(data, "big.xlsx")
    took = time.perf_counter() - t
    # relative to that baseline on the same machine, so load alone never fails it (0.4 s quiet, 7 s on a busy box)
    assert took <= max(5.0, 5 * base), (took, base)
    assert headers == HEAD and len(rows) > 5000

    app = create_app(str(tmp_path / "hub.db"), dev_login=True)
    with live_server(app) as base, httpx.Client(base_url=base, timeout=120) as ana, httpx.Client(base_url=base, timeout=120) as bob:
        ana.post("/auth/dev-login", json={"user": "ana", "tenant": "acme", "role": "analyst"}).raise_for_status()
        bob.post("/auth/dev-login", json={"user": "bob", "tenant": "globex", "role": "analyst"}).raise_for_status()
        up = lambda name, adm, data: ana.post("/api/statements", files={"file": (name, data)}, data={"administrator": adm})
        # a saved mapping for "Known", so the big file loads during the upload; "Fresh" loads on confirm
        s = ana.post("/api/statements", files={"file": ("k.csv", csv_bytes(GOOD))}, data={"administrator": "Known"}).json()
        ana.post(f"/api/statements/{s['id']}/mapping", json=s["suggestion"]).raise_for_status()
        fresh = up("fresh.xlsx", "Fresh", other).json()
        assert fresh["status"] == "needs_mapping"

        def worst_get_while(work):
            done, worst, out = threading.Event(), [0.0], {}

            def run():
                try:
                    out["r"] = work()
                finally:  # if work raises (a client timeout), stop sampling instead of spinning forever
                    done.set()
            th = threading.Thread(target=run)
            th.start()
            while not done.is_set():
                t0 = time.perf_counter()
                assert bob.get("/api/positions").status_code == 200
                worst[0] = max(worst[0], time.perf_counter() - t0)
                time.sleep(0.02)  # sample, don't flood: a tight loop starves the upload of the GIL on a busy machine
            th.join()
            return worst[0], out["r"]

        # a GET held up by a parse inside the lock would wait out the whole parse (took, measured above on this
        # machine); the lock is only held for the inserts, a fraction of that, so load raises both together
        bar = max(0.5, took / 3)
        worst, r = worst_get_while(lambda: up("known.xlsx", "Known", data))
        assert r.status_code == 201 and r.json()["status"] == "processed" and r.json()["positions"] > 5000
        assert worst <= bar, (worst, took)
        worst, r = worst_get_while(lambda: ana.post(f"/api/statements/{fresh['id']}/mapping", json=fresh["suggestion"]))
        assert r.status_code == 200 and r.json()["status"] == "processed"
        assert worst <= bar, (worst, took)
    app.state.con.close()


# ---- 2. two-person: every mapping that is not exactly the saved one waits, a new administrator included ----
def test_two_person_covers_a_renamed_administrator(login):
    adm, ana, ben = login(user="ad", role="admin"), login(), login(user="ben")
    load(ana, csv_bytes(GOOD), administrator="Larchwick Fund Services")
    adm.put("/api/settings", json={"two_person_mapping": True})
    renamed = "Larchwick Fund Services Ltd"
    a = upload(ana, csv_bytes(row("LP Two")), name="a.csv", administrator=renamed).json()
    b = upload(ana, csv_bytes(row("LP Four")), name="b.csv", administrator=renamed).json()
    assert a["status"] == b["status"] == "needs_mapping"
    r = ana.post(f"/api/statements/{a['id']}/mapping", json=a["suggestion"]).json()
    assert r["status"] == "awaiting_approval"  # a new name is not a way round the second person
    assert ana.post(f"/api/statements/{a['id']}/approve", json={}).status_code == 403
    assert ben.post(f"/api/statements/{a['id']}/approve", json={"note": "same administrator, new name"}).json()["status"] == "processed"
    # exactly the mapping now saved for that administrator: one person is enough
    assert ana.post(f"/api/statements/{b['id']}/mapping", json=b["suggestion"]).json()["status"] == "processed"
    sub = next(e for e in ana.get("/api/audit").json() if e["type"] == "mapping_submitted")["payload"]
    assert sub["first_mapping"] is True and sub["administrator"] == renamed


# ---- 3. approvals compare accounts, not display names ----
def test_dev_login_accounts_ignore_case_and_spaces(login):
    adm, ana, ana_again = login(user="ad", role="admin"), login(user="Ana"), login(user="ana")
    adm.put("/api/settings", json={"two_person_mapping": True})
    s = upload(ana, csv_bytes(GOOD)).json()
    assert ana.post(f"/api/statements/{s['id']}/mapping", json=s["suggestion"]).json()["status"] == "awaiting_approval"
    assert ana_again.post(f"/api/statements/{s['id']}/approve", json={}).status_code == 403  # same account
    assert ana.get(f"/api/statements/{s['id']}").json()["pending"]["submitted_by_id"] == "dev:ana"
    r = adm.post(f"/api/statements/{s['id']}/approve", json={})
    assert r.json()["status"] == "processed"
    ok = next(e for e in adm.get("/api/audit").json() if e["type"] == "mapping_approved")["payload"]
    assert (ok["submitted_by"], ok["submitted_by_id"], ok["approved_by"], ok["approved_by_id"]) == ("Ana", "dev:ana", "ad", "dev:ad")
    assert ana.get("/auth/me").json() == {"user": "Ana", "tenant": "acme", "role": "analyst"}


def test_oidc_accounts_with_the_same_name_are_different_people(tmp_path, monkeypatch):
    from mock_idp import MockIdP, rsa_key
    from test_sso import finish, get, start_login
    idp = MockIdP(rsa_key(seed=11))
    with live_server(idp.app) as idp_url:
        idp.base = idp_url
        for k, v in {"OIDC_ISSUER": idp_url, "OIDC_CLIENT_ID": "hub", "OIDC_CLIENT_SECRET": "s3cret",
                     "OIDC_TENANT_CLAIM": "tid", "HUB_SESSION_SECRET": "x" * 32}.items():
            monkeypatch.setenv(k, v)
        monkeypatch.delenv("OIDC_REDIRECT_URI", raising=False)
        hub = create_app(str(tmp_path / "hub.db"))
        with live_server(hub) as base:
            def sign(sub, role):
                idp.claims |= {"sub": sub, "preferred_username": "erin", "roles": [role]}
                cookie, cb = start_login(base)
                return finish(cb, cookie)[1]
            one, two = sign("u-1", "admin"), sign("u-2", "analyst")
            h = lambda ck: {"Cookie": f"session={ck}"}
            assert httpx.put(f"{base}/api/settings", json={"two_person_mapping": True}, headers=h(one)).status_code == 200
            s = httpx.post(f"{base}/api/statements", files={"file": ("a.csv", csv_bytes(GOOD))},
                           data={"administrator": "Test Admin"}, headers=h(one)).json()
            r = httpx.post(f"{base}/api/statements/{s['id']}/mapping", json=s["suggestion"], headers=h(one)).json()
            assert r["status"] == "awaiting_approval"
            assert httpx.post(f"{base}/api/statements/{s['id']}/approve", json={}, headers=h(one)).status_code == 403
            r = httpx.post(f"{base}/api/statements/{s['id']}/approve", json={}, headers=h(two))
            assert r.status_code == 200 and r.json()["status"] == "processed"  # same name, another account
            ok = next(e for e in get(f"{base}/api/audit", one).json() if e["type"] == "mapping_approved")["payload"]
            assert ok["submitted_by_id"] == f"{idp_url}|u-1" and ok["approved_by_id"] == f"{idp_url}|u-2"
        hub.state.con.close()


# ---- 4. pause stops loading, not only uploads ----
def test_pause_blocks_confirm_and_approve(login):
    adm, ana, ben = login(user="ad", role="admin"), login(), login(user="ben")
    adm.put("/api/settings", json={"two_person_mapping": True})
    a = upload(ana, csv_bytes(GOOD)).json()
    b = upload(ana, csv_bytes(row("LP Two")), name="b.csv").json()
    ana.post(f"/api/statements/{b['id']}/mapping", json=b["suggestion"])  # waits for a second person
    adm.put("/api/settings", json={"intake_paused": True})
    r = ana.post(f"/api/statements/{a['id']}/mapping", json=a["suggestion"])
    assert r.status_code == 423 and "paused" in r.json()["detail"]
    assert ben.post(f"/api/statements/{b['id']}/approve", json={}).status_code == 423
    assert ana.get(f"/api/statements/{a['id']}").json()["status"] == "needs_mapping"
    assert ben.post(f"/api/statements/{b['id']}/reject", json={"note": "wrong column"}).status_code == 200  # loads nothing
    adm.put("/api/settings", json={"intake_paused": False})
    assert ana.post(f"/api/statements/{a['id']}/mapping", json=a["suggestion"]).json()["status"] == "awaiting_approval"


# ---- 5. held webhooks ----
def pause_during_upload(app, monkeypatch, tenant="acme"):
    """An upload checks the pause first; switch it on while the file is being read, so the load is held."""
    real = ingest.read_table

    def read(data, name):
        assert app.state.lock.acquire(timeout=2), "the file was parsed while holding the app lock"
        try:
            app.state.con.execute("INSERT OR REPLACE INTO settings (tenant, intake_paused, two_person_mapping) VALUES (?, 1, 0)",
                                  (tenant,))
            app.state.con.commit()
        finally:
            app.state.lock.release()
        return real(data, name)
    monkeypatch.setattr(hm.ingest, "read_table", read)


def test_held_event_goes_only_to_hooks_that_existed(app, login, monkeypatch):
    adm, ana = login(user="ad", role="admin"), login()
    load(ana, csv_bytes(GOOD))  # saves the mapping, so the next file loads during its upload
    old = adm.post("/api/webhooks", json={"url": "https://old.acme.test/h"}).json()
    gone = adm.post("/api/webhooks", json={"url": "https://gone.acme.test/h"}).json()
    pause_during_upload(app, monkeypatch)
    assert upload(ana, csv_bytes(row("LP Two")), name="b.csv").json()["status"] == "processed"
    monkeypatch.undo()
    adm.post("/api/webhooks", json={"url": "https://new.acme.test/h"})  # added while paused
    assert adm.delete(f"/api/webhooks/{gone['id']}").status_code == 204  # deleted while paused
    assert hm.wait_webhooks(app) and app.state.sent == []
    adm.put("/api/settings", json={"intake_paused": False})
    assert hm.wait_webhooks(app)
    assert [u for u, _, _ in app.state.sent] == [old["url"]]
    held = next(e for e in adm.get("/api/audit").json() if e["type"] == "webhook_held")["payload"]
    assert held["webhook_ids"] == [old["id"], gone["id"]]


def test_held_events_wait_for_room_and_are_never_skipped(app, login, monkeypatch):
    adm, ana = login(user="ad", role="admin"), login()
    load(ana, csv_bytes(GOOD))
    adm.post("/api/webhooks", json={"url": "https://acme.test/h"})
    pause_during_upload(app, monkeypatch)
    for i in range(hm.MAX_IN_FLIGHT + 2):
        with hm.tx(app) as con:  # running again: the next upload passes its pause check, then is paused mid-read
            con.execute("UPDATE settings SET intake_paused = 0 WHERE tenant = 'acme'")
            con.commit()
        assert upload(ana, csv_bytes(row(f"LP {i}")), name=f"{i}.csv").json()["status"] == "processed"
    monkeypatch.undo()
    gate, sent = threading.Event(), []
    app.state.webhook_sender = lambda url, body, headers: (gate.wait(10), sent.append(json.loads(body)["statement_id"]))
    adm.put("/api/settings", json={"intake_paused": False})
    time.sleep(0.2)
    assert app.state.in_flight["acme"] == hm.MAX_IN_FLIGHT
    with hm.tx(app) as con:
        assert con.execute("SELECT COUNT(*) FROM held_hooks").fetchone()[0] == 2  # still held, not dropped
    gate.set()
    assert hm.wait_webhooks(app)
    assert len(sent) == hm.MAX_IN_FLIGHT + 2 and set(sent[-2:]) == set(sorted(sent)[-2:])  # held ones go oldest first
    t = types(adm)
    assert "webhook_skipped" not in t and t.count("webhook_sent") == hm.MAX_IN_FLIGHT + 2


# ---- 6. API docs only with dev login ----
def test_api_docs_only_with_dev_login(tmp_path, login):
    prod = create_app(str(tmp_path / "prod.db"), env={"HUB_SESSION_SECRET": "x" * 32})
    from fastapi.testclient import TestClient
    c = TestClient(prod)
    for path in ("/docs", "/redoc", "/openapi.json"):
        r = c.get(path)
        assert r.status_code == 404, path
        assert "cdn.jsdelivr.net" not in r.headers["Content-Security-Policy"] and "'unsafe-inline'" not in r.headers["Content-Security-Policy"]
    prod.state.con.close()
    dev = login()
    assert dev.get("/docs").status_code == 200 and dev.get("/openapi.json").status_code == 200
