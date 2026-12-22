"""WO-6: the Tester's findings, server side. Browser behaviour is in test_ui_tabs.py."""
from conftest import GOOD, HEAD, SAMPLES, csv_bytes, load, upload
from fastapi.testclient import TestClient

from hub.main import create_app

FUND, LP = "Quillfield Growth Partners III", "Ashwell County Pension Scheme"


def types(c):
    return [e["type"] for e in c.get("/api/audit").json()]


def row(lp):
    return GOOD[:1] + [lp] + GOOD[2:]


def two_quarters(c):
    for q in ("2026Q2", "2026Q3"):
        f = SAMPLES / f"larchwick_fund_services_{q}.csv"
        load(c, f.read_bytes(), name=f.name, administrator="Larchwick Fund Services")


# ---- 1. double submit: the same bid or webhook twice is a 409 ----
def test_same_bid_twice_is_409(login):
    c = login()
    two_quarters(c)
    bid = {"fund_name": FUND, "lp_name": LP, "reference_date": "2026-06-30", "close_date": "2026-12-31",
           "bidder": "Harbour Lane", "pct_of_nav": "92.5"}
    assert c.post("/api/bids", json=bid).status_code == 201
    r = c.post("/api/bids", json=bid | {"bidder": " harbour  LANE ", "pct_of_nav": 92.50, "fund_name": FUND.upper()})
    assert r.status_code == 409 and "already saved" in r.json()["detail"]
    for other in ({"pct_of_nav": "92.6"}, {"close_date": "2026-12-30"}, {"bidder": "Oakmere"}, {"reference_date": "2026-09-30"}):
        assert c.post("/api/bids", json=bid | other).status_code == 201, other
    assert len(c.get("/api/bids").json()) == 5


def test_same_webhook_url_twice_is_409(login):
    adm = login(user="ad", role="admin")
    assert adm.post("/api/webhooks", json={"url": "https://acme.test/h"}).status_code == 201
    r = adm.post("/api/webhooks", json={"url": " https://acme.test/h "})
    assert r.status_code == 409 and len(adm.get("/api/webhooks").json()) == 1
    assert login(user="bo", tenant="globex", role="admin").post("/api/webhooks", json={"url": "https://acme.test/h"}).status_code == 201


# ---- 2. header-only file ----
def test_header_only_file_is_422_and_saves_no_mapping(login):
    c = login()
    for name, data in (("empty.csv", csv_bytes()), ("blank.csv", csv_bytes() + b",,,\n\n")):
        r = upload(c, data, name=name)
        assert r.status_code == 422 and r.json()["detail"] == "The file has no data rows.", name
    assert types(c).count("upload_rejected") == 2
    assert c.get("/api/statements").json() == []
    # nothing was saved: a real file from the same administrator still asks for its mapping
    assert upload(c, csv_bytes(GOOD)).json()["status"] == "needs_mapping"


# ---- 4. discard a mistaken upload ----
def test_discard_takes_a_waiting_file_out_and_allows_it_again(login):
    adm, ana, ro = login(user="ad", role="admin"), login(), login(user="ro", role="read_only")
    s = upload(ana, csv_bytes(GOOD)).json()
    again = upload(ana, csv_bytes(GOOD)).json()  # re-upload while it waits: the same statement, still waiting
    assert again["duplicate_file"] is True and again["id"] == s["id"] and again["status"] == "needs_mapping"
    assert ro.post(f"/api/statements/{s['id']}/discard").status_code == 403
    assert login(user="bo", tenant="globex").post(f"/api/statements/{s['id']}/discard").status_code == 404
    r = ana.post(f"/api/statements/{s['id']}/discard")
    assert r.status_code == 200 and r.json()["status"] == "discarded"
    assert ana.post(f"/api/statements/{s['id']}/discard").status_code == 409
    assert ana.post(f"/api/statements/{s['id']}/mapping", json=s["suggestion"]).status_code == 409
    e = next(e for e in ana.get("/api/audit").json() if e["type"] == "statement_discarded")["payload"]
    assert e["statement_id"] == s["id"] and e["was"] == "needs_mapping" and len(e["sha256"]) == 64
    fresh = upload(ana, csv_bytes(GOOD)).json()  # the same file can come in again
    assert fresh["duplicate_file"] is False and fresh["id"] != s["id"]
    # waiting for approval can be discarded too; a processed file cannot
    adm.put("/api/settings", json={"two_person_mapping": True})
    assert ana.post(f"/api/statements/{fresh['id']}/mapping", json=fresh["suggestion"]).json()["status"] == "awaiting_approval"
    assert ana.post(f"/api/statements/{fresh['id']}/discard").json()["status"] == "discarded"
    adm.put("/api/settings", json={"two_person_mapping": False})
    done = load(ana, csv_bytes(row("LP Two")), name="b.csv")
    assert ana.post(f"/api/statements/{done['id']}/discard").status_code == 409


# ---- 5. plain error text ----
def test_validation_errors_are_sentences_with_request_id(login):
    c = login()
    load(c, csv_bytes(row("LP Two"), ["Fund A", "LP One", "2026-03-31", "USD", "1000", "600", "100", "n/a", "400", "500", "60", "10", "0"]))
    ex = c.get("/api/exceptions?status=open").json()
    r = c.post(f"/api/exceptions/{ex[0]['id']}/resolve", json={"note": "  "})
    assert r.status_code == 422 and r.json()["detail"] == "Add a note." and r.json()["request_id"]
    assert isinstance(r.json()["errors"], list)
    r = c.post(f"/api/exceptions/{ex[0]['id']}/resolve", json={"note": "x" * 2001})
    assert r.json()["detail"] == "Notes are up to 2,000 characters."
    two_quarters(c)
    r = c.get("/api/rollforward", params={"fund": FUND, "lp": LP, "reference_date": "2026-09-30", "close_date": "2026-06-30"})
    assert r.status_code == 422 and r.json()["detail"] == "The closing date is before the reference date."
    r = c.get("/api/rollforward", params={"fund": FUND, "lp": LP, "reference_date": "2026-03-31"})
    assert r.status_code == 404 and "Loaded: 2026-09-30, 2026-06-30." in r.json()["detail"]


# ---- 6. a restated file: R5 names the file the rows are already loaded from ----
def test_r5_names_the_earlier_file(login):
    c = login()
    first = load(c, csv_bytes(GOOD))
    again = load(c, csv_bytes(GOOD, head=HEAD[:-1] + ["Gains"]), name="restated.csv")  # same rows, other bytes
    assert again["positions"] == 0 and again["exceptions"] == 1
    ex = c.get("/api/exceptions?status=open").json()[0]
    assert ex["rules"] == ["R5_duplicate"] and f"already loaded from file {first['id']}." in ex["reasons_by_rule"]["R5_duplicate"]


# ---- 9. webhooks over https only without dev login ----
def test_webhooks_need_https_without_dev_login(tmp_path, login):
    assert login(user="ad", role="admin").post("/api/webhooks", json={"url": "http://acme.test/h"}).status_code == 201  # dev: http ok
    from fastapi import Request
    from hub.main import sign_in
    app = create_app(str(tmp_path / "prod.db"))

    @app.post("/_test_sign_in")  # test-only: no dev login here, so sign in straight through the session
    def _sign(request: Request):
        sign_in(request, {"user": "ad", "tenant": "acme", "role": "admin"}, "test:ad")

    with TestClient(app, base_url="https://testserver") as c:
        c.post("/_test_sign_in")
        r = c.post("/api/webhooks", json={"url": "http://acme.test/h"})
        assert r.status_code == 422 and r.json()["detail"] == "Webhooks need an https URL."
        assert c.post("/api/webhooks", json={"url": "https://acme.test/h"}).status_code == 201
