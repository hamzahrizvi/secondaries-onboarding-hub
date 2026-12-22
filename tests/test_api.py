import hashlib
import hmac
import io
import json
import sqlite3

import openpyxl
from fastapi.testclient import TestClient

from conftest import GOOD, HEAD, SAMPLES, csv_bytes, load, upload
from hub.main import create_app


def test_auth_required_and_dev_login(app, login):
    c = TestClient(app)
    for path in ("/api/schema", "/api/statements", "/api/positions", "/api/portfolio", "/api/exceptions",
                 "/api/audit", "/api/audit/verify", "/api/webhooks"):
        assert c.get(path).status_code == 401, path
    assert c.get("/auth/me").status_code == 401
    assert c.post("/auth/dev-login", json={"user": "a", "tenant": "t", "role": "boss"}).status_code == 422
    c = login(role="admin")
    assert c.get("/auth/me").json() == {"user": "ana", "tenant": "acme", "role": "admin"}
    assert c.post("/auth/logout").status_code == 200 and c.get("/auth/me").status_code == 401


def test_dev_login_off_is_404(tmp_path):
    c = TestClient(create_app(str(tmp_path / "x.db")))
    assert c.post("/auth/dev-login", json={"user": "a", "tenant": "t", "role": "admin"}).status_code == 404


def test_schema(login):
    j = login().get("/api/schema").json()
    assert "recallable_distributions" in j["fields"] and "recallable_distributions" not in j["required"]
    assert len(j["required"]) == 13


def test_upload_suggest_confirm_then_saved_mapping_reused(login):
    c = login()
    r = upload(c, csv_bytes(GOOD))
    assert r.status_code == 201
    j = r.json()
    assert j["status"] == "needs_mapping" and j["headers"] == HEAD and j["sample_rows"] == [GOOD]
    assert j["suggestion"]["suggested_by"] == "heuristic" and j["suggestion"]["mapping"]["Paid In"] == "contributions"
    r = c.post(f"/api/statements/{j['id']}/mapping", json=j["suggestion"])
    assert r.status_code == 200
    assert r.json() == {"id": j["id"], "status": "processed", "positions": 1, "exceptions": 0, "duplicate_file": False}
    assert c.post(f"/api/statements/{j['id']}/mapping", json=j["suggestion"]).status_code == 409
    # next file from the same administrator, columns in another order and case: loads with no questions
    # (an added column is column drift since WO-7: tests/test_wo7.py)
    head2 = [h.upper() for h in HEAD[::-1]]
    row2 = (["Fund A", "LP One", "2026-06-30"] + GOOD[3:])[::-1]
    r = upload(c, csv_bytes(row2, head=head2), administrator="  test admin ")
    assert r.status_code == 201 and r.json()["status"] == "processed" and r.json()["positions"] == 1
    p = c.get("/api/positions").json()
    assert [x["as_of_date"] for x in p] == ["2026-03-31", "2026-06-30"] and p[0]["nav"] == "550.00"
    pf = c.get("/api/portfolio").json()
    assert pf == [{"fund_name": "Fund A", "lp_name": "LP One", "currency": "USD", "commitment": "1000.00",
                   "nav": "550.00", "unfunded": "400.00", "as_of_date": "2026-06-30"}]
    sts = c.get("/api/statements").json()
    assert [s["id"] for s in sts] == [2, 1] and sts[1]["uploaded_by"] == "ana"


def test_missing_source_column_asks_again(login):
    c = login()
    load(c, csv_bytes(GOOD))
    head = HEAD[:-1] + ["Gain"]
    r = upload(c, csv_bytes(GOOD[:2] + ["2026-06-30"] + GOOD[3:], head=head))
    assert r.json()["status"] == "needs_mapping"


def test_idempotent_reupload(login):
    c = login()
    data = csv_bytes(GOOD)
    first = load(c, data)
    r = upload(c, data, name="renamed.csv")
    assert r.status_code == 200
    assert r.json()["duplicate_file"] is True and r.json()["id"] == first["id"] and r.json()["positions"] == 1
    assert len(c.get("/api/positions").json()) == 1 and len(c.get("/api/statements").json()) == 1


def test_mapping_validation_422(login):
    c = login()
    j = upload(c, csv_bytes(GOOD)).json()
    base = j["suggestion"]
    bad_cases = [
        ({**base, "mapping": {**base["mapping"], "Fund": "fund_label"}}, "fund_label"),
        ({**base, "mapping": {**base["mapping"], "Fund": "lp_name"}}, "more than once"),
        ({**base, "mapping": {**base["mapping"], "Fund": None}}, "fund_name"),
        ({**base, "date_format": "yyyy-mm-dd"}, "date_format"),
    ]
    for body, word in bad_cases:
        r = c.post(f"/api/statements/{j['id']}/mapping", json=body)
        assert r.status_code == 422 and word in r.json()["detail"], r.text
    assert c.post(f"/api/statements/{j['id']}/mapping", json={**base, "decimal": ";"}).status_code == 422
    assert c.get(f"/api/statements/{j['id']}").json()["status"] == "needs_mapping"


def test_upload_limits(login):
    c = login()
    assert upload(c, b"a,b\n1,2\n", name="s.txt").status_code == 415
    assert upload(c, b"a" * (5 * 1024 * 1024 + 1)).status_code == 413
    assert upload(c, b"").status_code == 422
    assert c.post("/api/statements", files={"file": ("s.csv", b"a\n1\n")}).status_code == 422


def test_bad_value_is_exception_not_crash(login):
    c = login()
    j = load(c, csv_bytes(GOOD, GOOD[:1] + ["LP Two"] + GOOD[2:4] + ["n/a"] + GOOD[5:]))
    assert (j["positions"], j["exceptions"]) == (1, 1)
    ex = c.get("/api/exceptions?status=open").json()[0]
    assert ex["rules"] == ["R0_parse"] and ex["raw"]["Commitment"] == "n/a" and ex["status"] == "open"
    assert ex["row_number"] == 2 and ex["resolution_note"] is None and "n/a" in ex["reasons"][0]


def test_decimal_comma_and_date_format(login):
    c = login()
    row = ["Fund B", "LP", "31/12/2026", "EUR", "1.000,00", "600,00", "100,00", "550,00", "400,00", "500,00", "60,00", "10,00", "0,00"]
    j = upload(c, "\n".join(";".join(r) for r in [HEAD, row]).encode(), name="semi.csv", administrator="Semi").json()
    assert j["suggestion"]["decimal"] == "," and j["suggestion"]["date_format"] == "%d/%m/%Y"
    r = c.post(f"/api/statements/{j['id']}/mapping", json=j["suggestion"]).json()
    assert r["positions"] == 1
    assert c.get("/api/positions?fund=fund b").json()[0]["commitment"] == "1000.00"
    assert c.get("/api/positions?fund=Fund").json() == []


def test_resolve_exception(login):
    c = login()
    load(c, csv_bytes(GOOD[:3] + ["XYZ"] + GOOD[4:]))
    ex = c.get("/api/exceptions").json()[0]
    assert ex["rules"] == ["R4_currency"]
    assert c.post(f"/api/exceptions/{ex['id']}/resolve", json={"note": "  "}).status_code == 422
    assert login(role="read_only").post(f"/api/exceptions/{ex['id']}/resolve", json={"note": "x"}).status_code == 403
    r = c.post(f"/api/exceptions/{ex['id']}/resolve", json={"note": "Administrator confirmed USD"})
    assert r.status_code == 200 and r.json()["status"] == "resolved" and r.json()["resolution_note"] == "Administrator confirmed USD"
    assert c.post(f"/api/exceptions/{ex['id']}/resolve", json={"note": "again"}).status_code == 409
    assert c.get("/api/exceptions?status=open").json() == [] and len(c.get("/api/exceptions?status=resolved").json()) == 1


def test_roles(login):
    ro = login(user="rita", role="read_only")
    assert upload(ro, csv_bytes(GOOD)).status_code == 403
    assert ro.get("/api/positions").status_code == 200 and ro.get("/api/audit").status_code == 200
    an = login(role="analyst")
    j = upload(an, csv_bytes(GOOD)).json()
    assert ro.post(f"/api/statements/{j['id']}/mapping", json=j["suggestion"]).status_code == 403
    assert an.post("/api/webhooks", json={"url": "https://example.test/h"}).status_code == 403
    assert an.get("/api/webhooks").status_code == 403
    assert ro.post("/api/webhooks", json={"url": "https://example.test/h"}).status_code == 403


def test_tenant_isolation(login):
    a, b = login(tenant="acme"), login(user="bob", tenant="globex", role="admin")
    j = load(a, csv_bytes(GOOD, GOOD[:1] + ["LP Two"] + GOOD[2:3] + ["XYZ"] + GOOD[4:]))
    ex = a.get("/api/exceptions").json()[0]
    # b sees nothing of a's and gets 404 on a's objects
    for path in ("/api/statements", "/api/positions", "/api/portfolio", "/api/exceptions", "/api/audit"):
        body = b.get(path).json()
        assert all("acme" not in json.dumps(x) for x in body), path
    assert b.get("/api/statements").json() == [] and b.get("/api/positions").json() == []
    assert b.get(f"/api/statements/{j['id']}").status_code == 404
    assert b.post(f"/api/statements/{j['id']}/mapping", json={"mapping": {}, "date_format": "%Y", "decimal": "."}).status_code == 404
    assert b.post(f"/api/exceptions/{ex['id']}/resolve", json={"note": "x"}).status_code == 404
    assert b.get("/api/statements/999").status_code == 404 and b.get("/api/statements/abc").status_code == 404
    # same file bytes in another tenant is not a duplicate, and R5 does not look across tenants
    r = upload(b, csv_bytes(GOOD, GOOD[:1] + ["LP Two"] + GOOD[2:3] + ["XYZ"] + GOOD[4:]), administrator="Test Admin")
    assert r.status_code == 201 and r.json()["status"] == "needs_mapping"  # mappings are per tenant too
    r = b.post(f"/api/statements/{r.json()['id']}/mapping", json=r.json()["suggestion"]).json()
    assert (r["positions"], r["exceptions"]) == (1, 1)
    hook = b.post("/api/webhooks", json={"url": "https://globex.test/h"}).json()
    assert a.delete(f"/api/webhooks/{hook['id']}").status_code in (403, 404)
    assert login(user="ann", tenant="acme", role="admin").delete(f"/api/webhooks/{hook['id']}").status_code == 404


def test_webhooks_signed_and_per_tenant(app, login):
    adm = login(role="admin")
    other = login(user="bob", tenant="globex", role="admin")
    assert adm.post("/api/webhooks", json={"url": "ftp://x.test/h"}).status_code == 422
    assert adm.post("/api/webhooks", json={"url": "not a url"}).status_code == 422
    r = adm.post("/api/webhooks", json={"url": "https://acme.test/hook"})
    assert r.status_code == 201 and len(r.json()["secret"]) >= 32
    hook = r.json()
    other.post("/api/webhooks", json={"url": "https://globex.test/hook"})
    assert adm.get("/api/webhooks").json() == [{"id": hook["id"], "url": hook["url"], "created_at": adm.get("/api/webhooks").json()[0]["created_at"]}]
    j = load(adm, csv_bytes(GOOD))
    assert len(app.state.sent) == 1
    url, body, headers = app.state.sent[0]
    assert url == "https://acme.test/hook"
    assert json.loads(body) == {"event": "statement.processed", "statement_id": j["id"], "tenant": "acme", "positions": 1, "exceptions": 0}
    want = "sha256=" + hmac.new(hook["secret"].encode(), body, hashlib.sha256).hexdigest()
    assert headers["X-Hub-Signature-256"] == want
    assert adm.delete(f"/api/webhooks/{hook['id']}").status_code == 204
    assert adm.get("/api/webhooks").json() == []
    load(adm, csv_bytes(GOOD[:1] + ["LP Two"] + GOOD[2:]), name="b.csv")
    assert len(app.state.sent) == 1


def test_webhook_failure_is_logged_not_raised(app, login):
    adm = login(role="admin")
    adm.post("/api/webhooks", json={"url": "https://acme.test/hook"})
    def boom(*a):
        raise RuntimeError("down")
    app.state.webhook_sender = boom
    assert load(adm, csv_bytes(GOOD))["positions"] == 1
    assert "webhook_failed" in [e["type"] for e in adm.get("/api/audit").json()]


def test_audit_chain_events_and_tamper(app, login, tmp_path):
    c = login(role="admin")
    c.post("/api/webhooks", json={"url": "https://acme.test/hook"})
    data = csv_bytes(GOOD, GOOD[:3] + ["XYZ"] + GOOD[4:])
    load(c, data)
    upload(c, data)
    ex = c.get("/api/exceptions").json()[0]
    c.post(f"/api/exceptions/{ex['id']}/resolve", json={"note": "ok"})
    login(user="bob", tenant="globex")
    types = [e["type"] for e in c.get("/api/audit").json()]
    for t in ("login", "webhook_created", "upload", "mapping_suggested", "mapping_confirmed", "statement_processed",
              "webhook_sent", "duplicate_file", "exception_resolved"):
        assert t in types, t
    entries = c.get("/api/audit").json()
    assert all(e["actor"] == "user:ana" for e in entries)
    confirmed = next(e for e in entries if e["type"] == "mapping_confirmed")
    assert confirmed["payload"]["mapping"]["Paid In"] == "contributions"
    v = c.get("/api/audit/verify").json()
    assert v == {"ok": True, "events": len(entries) + 1, "broken_at": None}  # + bob's login, global chain
    con = sqlite3.connect(tmp_path / "hub.db")
    con.executescript("DROP TRIGGER audit_no_update; DROP TRIGGER audit_no_delete; DROP TRIGGER audit_no_replace;")  # a tamperer needs schema access
    con.execute("UPDATE audit SET payload_json = '{\"note\": \"edited\"}' WHERE id = 3")
    con.commit()
    v = c.get("/api/audit/verify").json()
    assert v["ok"] is False and v["broken_at"] == 3


def test_audit_detects_removed_tail(login, tmp_path):
    c = login()
    load(c, csv_bytes(GOOD))
    con = sqlite3.connect(tmp_path / "hub.db")
    con.executescript("DROP TRIGGER audit_no_update; DROP TRIGGER audit_no_delete; DROP TRIGGER audit_no_replace;")  # a tamperer needs schema access
    last = con.execute("SELECT max(id) FROM audit").fetchone()[0]
    con.execute("DELETE FROM audit WHERE id = ?", (last,))
    con.commit()
    assert c.get("/api/audit/verify").json()["ok"] is False


def test_samples_load_with_suggestions(login):
    c = login()
    want = {"larchwick_fund_services_2026Q2.csv": ("Larchwick Fund Services", {"R1_roll_forward"}),
            "brennwald_fondsverwaltung_2026Q2.csv": ("Brennwald Fondsverwaltung", {"R2_unfunded", "R3_quarter_end"}),
            "saltmarsh_administration_2026Q1.xlsx": ("Saltmarsh Administration", {"R5_duplicate"})}
    for name, (adm, rules) in want.items():
        j = load(c, (SAMPLES / name).read_bytes(), name=name, administrator=adm)
        got = {r for e in c.get("/api/exceptions").json() if e["statement_id"] == j["id"] for r in e["rules"]}
        assert got == rules, name
        assert 6 <= j["positions"] + j["exceptions"] <= 10


def test_xlsx_text_cells(login):
    wb = openpyxl.Workbook()
    wb.active.append(HEAD)
    wb.active.append(GOOD)
    buf = io.BytesIO()
    wb.save(buf)
    j = load(login(), buf.getvalue(), name="s.xlsx")
    assert j["positions"] == 1


def test_ui_served(app):
    r = TestClient(app).get("/")
    assert r.status_code == 200 and "Exceptions" in r.text and "alert(" not in r.text and "confirm(" not in r.text


def test_second_quarter_sample_loads_without_asking(login):
    c = login()
    q2 = load(c, (SAMPLES / "larchwick_fund_services_2026Q2.csv").read_bytes(), name="q2.csv", administrator="Larchwick Fund Services")
    assert (q2["positions"], q2["exceptions"]) == (7, 1)
    r = upload(c, (SAMPLES / "larchwick_fund_services_2026Q3.csv").read_bytes(), name="q3.csv", administrator="Larchwick Fund Services")
    assert r.status_code == 201 and r.json()["status"] == "processed"
    assert (r.json()["positions"], r.json()["exceptions"]) == (8, 0)
    pf = {(p["fund_name"], p["lp_name"]): p for p in c.get("/api/portfolio").json()}
    assert len(pf) == 8 and all(p["as_of_date"] == "2026-09-30" for p in pf.values())
