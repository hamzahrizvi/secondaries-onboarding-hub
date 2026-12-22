"""WO-4 Part B: roll-forward, notices and bids over the API, on the Larchwick Q2 and Q3 samples."""
from conftest import SAMPLES, load

FUND, LP = "Quillfield Growth Partners III", "Ashwell County Pension Scheme"
Q2, Q3 = "2026-06-30", "2026-09-30"


def loaded(login, **kw):
    c = login(**kw)
    for q in ("2026Q2", "2026Q3"):
        f = SAMPLES / f"larchwick_fund_services_{q}.csv"
        load(c, f.read_bytes(), name=f.name, administrator="Larchwick Fund Services")
    return c


def rf(c, **q):
    return c.get("/api/rollforward", params={"fund": FUND, "lp": LP, "reference_date": Q2, "close_date": "2026-12-31"} | q)


def test_rollforward_from_statements_and_notices(login):
    c = loaded(login)
    r = rf(c, fund="  quillfield growth   PARTNERS iii ", lp=LP.upper())  # case and spaces do not matter
    assert r.status_code == 200
    j = r.json()
    # Q3 statement: 500,000 called, 250,000 distributed since the Q2 reference
    assert j | {"flows": None, "warnings": None} == {
        "fund_name": FUND, "lp_name": LP, "currency": "USD", "reference_date": Q2, "close_date": "2026-12-31",
        "nav_reference": "14625000.50", "unfunded_reference": "10000000.00", "calls_since": "500000.00",
        "distributions_since": "250000.00", "adjusted_nav": "14875000.50", "unfunded_close": "9500000.00",
        "latest_reported": {"as_of_date": Q3, "nav": "15185000.75", "unfunded": "9500000.00"}, "flows": None, "warnings": None,
        "reference_position_id": j["reference_position_id"]}  # WO-8 added it; checked against the Q2 position below
    q2 = next(p for p in c.get("/api/positions").json() if p["as_of_date"] == "2026-06-30" and p["lp_name"] == LP)
    assert j["reference_position_id"] == q2["id"]
    sid = j["flows"][0]["source"]
    assert sid.startswith("statement:") and [f["type"] for f in j["flows"]] == ["call", "distribution"] and j["warnings"] == []

    n = c.post("/api/cashflows", json={"fund_name": FUND, "lp_name": LP, "date": "2026-11-15", "type": "call",
                                       "amount": 120000, "note": "Notice 14"})
    assert n.status_code == 201 and n.json()["amount"] == "120000.00"
    c.post("/api/cashflows", json={"fund_name": FUND, "lp_name": LP, "date": "2026-12-20", "type": "distribution", "amount": "30000.555"})
    j = rf(c).json()
    assert j["calls_since"] == "620000.00" and j["distributions_since"] == "280000.56"  # half-up on the notice
    assert j["adjusted_nav"] == "14964999.95" and j["unfunded_close"]  # 14,625,000.50 + 620,000 - 280,000.555, rounded once == "9380000.00"
    assert [f["source"] for f in j["flows"]] == [sid, sid, f"manual:{n.json()['id']}", f"manual:{n.json()['id'] + 1}"]
    assert rf(c, close_date="2026-11-30").json()["distributions_since"] == "250000.00"  # after closing: not counted
    assert [f["note"] for f in c.get("/api/cashflows", params={"fund": FUND.lower(), "lp": LP}).json()] == ["Notice 14", ""]
    assert "cashflow_added" in [e["type"] for e in c.get("/api/audit").json()]


def test_rollforward_errors(login):
    c = loaded(login)
    assert c.get("/api/rollforward", params={"fund": FUND, "lp": LP}).status_code == 422
    assert c.get("/api/rollforward", params={"fund": FUND, "reference_date": Q2}).status_code == 422
    assert rf(c, lp="   ").status_code == 422
    assert rf(c, reference_date="30/06/2026").status_code == 422
    assert rf(c, close_date="2026-02-30").status_code == 422
    assert rf(c, close_date="2026-03-31").status_code == 422  # before the reference date
    assert rf(c, reference_date="2026-03-31").status_code == 404  # nothing loaded at that date
    assert rf(c, lp="Nobody").status_code == 404
    assert rf(login(user="bob", tenant="globex")).status_code == 404  # another client's interest does not exist
    assert login(user="ro", role="read_only").get("/api/rollforward").status_code == 422  # any role may read


def test_cashflow_rules(login):
    c = loaded(login)
    post = lambda **b: c.post("/api/cashflows", json={"fund_name": FUND, "lp_name": LP, "date": "2026-10-15",
                                                      "type": "call", "amount": "1000"} | b)
    assert post(type="fee").status_code == 422
    assert post(amount=0).status_code == 422 and post(amount="-5").status_code == 422 and post(amount="lots").status_code == 422
    assert post(date="15/10/2026").status_code == 422
    r = post(date=Q3)
    assert r.status_code == 422 and Q3 in r.json()["detail"]  # on or before the latest statement, which it names
    assert post(lp_name="Nobody").status_code == 404
    assert post().status_code == 201
    assert post(amount=1000.0).status_code == 409  # same notice again
    assert post(type="distribution").status_code == 201
    assert login(user="ro", role="read_only").post("/api/cashflows", json={}).status_code == 403
    assert login(user="bob", tenant="globex").get("/api/cashflows").json() == []


def test_bids_stored_and_ranked(login):
    c = loaded(login)
    bid = lambda **b: c.post("/api/bids", json={"fund_name": FUND, "lp_name": LP, "reference_date": Q2,
                                                "close_date": "2026-12-31", "bidder": "Harbour Lane", "pct_of_nav": "92.5"} | b)
    r = bid()
    assert r.status_code == 201
    j = r.json()
    # 14,625,000.50 x 92.5% = 13,528,125.4625; + 500,000 - 250,000 = 13,778,125.46; + 9,500,000 unfunded
    assert j["price_at_reference"] == "13528125.46" and j["settlement_price"] == "13778125.46"
    assert j["total_exposure"] == "23278125.46" and j["discount_pct"] == "7.5"
    assert j["implied_pct_of_adjusted_nav"] == "92.63"  # 13,778,125.46 / 14,875,000.50
    assert j["pct_of_nav"] == "92.5" and j["bidder"] == "Harbour Lane" and isinstance(j["id"], int)
    # on the Q3 reference date with a number, not a string
    q3 = bid(reference_date=Q3, bidder="Oakmere", pct_of_nav=94).json()
    assert q3["settlement_price"] == q3["price_at_reference"] and q3["implied_pct_of_adjusted_nav"] == "94.00"
    bid(bidder="Low", pct_of_nav=80)
    ranked = c.get("/api/bids", params={"fund": FUND, "lp": LP.lower()}).json()
    assert [b["bidder"] for b in ranked] == ["Oakmere", "Harbour Lane", "Low"]
    assert ranked[1] == j  # stored as computed at that moment
    for bad in (0, -1, "200.0001", 201, "92.12345", "abc", True):
        assert bid(pct_of_nav=bad).status_code == 422, bad
    assert bid(pct_of_nav=200).status_code == 201
    assert bid(pct_of_nav="1e2").json()["pct_of_nav"] == "100"
    assert bid(bidder="  ").status_code == 422
    assert bid(reference_date="2026-03-31").status_code == 404
    assert bid(close_date="2026-01-01").status_code == 422
    assert login(user="ro", role="read_only").post("/api/bids", json={}).status_code == 403
    assert login(user="bob", tenant="globex").get("/api/bids").json() == []
    assert [e["type"] for e in c.get("/api/audit").json()].count("bid_saved") == 5
