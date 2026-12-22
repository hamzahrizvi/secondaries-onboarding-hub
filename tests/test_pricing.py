"""WO-4 Part A: hub.pricing, every expected number worked out by hand in the comments."""
from datetime import date
from decimal import Decimal

import pytest

from hub.pricing import price_bid, roll_forward

D = date.fromisoformat


def pos(id, as_of, nav, unfunded, calls="0", dists="0", stmt=None):
    return {"id": id, "statement_id": stmt or 10 + id, "fund_name": "Alpha Fund III", "lp_name": "Pension A",
            "currency": "EUR", "as_of_date": D(as_of), "nav": Decimal(nav), "unfunded": Decimal(unfunded),
            "period_contributions": Decimal(calls), "period_distributions": Decimal(dists)}


def man(id, on, typ, amount):
    return {"id": id, "date": D(on), "type": typ, "amount": Decimal(amount)}


# Q4 2025 is the usual reference. Q1: 60k called, 25k distributed; Q2: no call (zero, not listed), 40k distributed.
POSITIONS = [
    pos(1, "2025-12-31", "1000000.00", "400000.00", calls="50000.00"),
    pos(2, "2026-03-31", "1080000.00", "340000.00", calls="60000.00", dists="25000.00"),
    pos(3, "2026-06-30", "1100000.00", "340000.00", dists="40000.00"),
]
MANUAL = [
    man(1, "2026-02-15", "call", "10000.00"),          # inside Q1 statement (<= L) -> excluded with warning
    man(2, "2026-07-20", "call", "30000.00"),          # after L, inside (R, C] -> counts
    man(3, "2026-08-10", "distribution", "12345.67"),  # after L, inside (R, C] -> counts
    man(4, "2026-12-01", "call", "5000.00"),           # after C -> ignored
    man(5, "2025-11-30", "distribution", "999.00"),    # before R -> ignored
]


def rf_main():
    return roll_forward(POSITIONS, MANUAL, D("2025-12-31"), D("2026-09-30"))


def test_roll_forward_full_case():
    rf = rf_main()
    # L = 2026-06-30 (latest position <= C).
    # calls_since = 60,000 (Q1 stmt) + 30,000 (manual 2)            = 90,000.00
    # dists_since = 25,000 (Q1) + 40,000 (Q2) + 12,345.67 (manual 3) = 77,345.67
    # adjusted    = 1,000,000 + 90,000 - 77,345.67                   = 1,012,654.33
    # unfunded    = 400,000 - 90,000                                 = 310,000.00
    assert rf["fund_name"] == "Alpha Fund III" and rf["lp_name"] == "Pension A" and rf["currency"] == "EUR"
    assert rf["reference_date"] == "2025-12-31" and rf["close_date"] == "2026-09-30"
    assert rf["nav_reference"] == "1000000.00" and rf["unfunded_reference"] == "400000.00"
    assert rf["calls_since"] == "90000.00"
    assert rf["distributions_since"] == "77345.67"
    assert rf["adjusted_nav"] == "1012654.33"
    assert rf["unfunded_close"] == "310000.00"
    assert rf["latest_reported"] == {"as_of_date": "2026-06-30", "nav": "1100000.00", "unfunded": "340000.00"}
    assert rf["flows"] == [
        {"date": "2026-03-31", "type": "call", "amount": "60000.00", "source": "statement:12"},
        {"date": "2026-03-31", "type": "distribution", "amount": "25000.00", "source": "statement:12"},
        {"date": "2026-06-30", "type": "distribution", "amount": "40000.00", "source": "statement:13"},
        {"date": "2026-07-20", "type": "call", "amount": "30000.00", "source": "manual:2"},
        {"date": "2026-08-10", "type": "distribution", "amount": "12345.67", "source": "manual:3"},
    ]
    # Unfunded check: 400,000 - 60,000 statement calls = 340,000 = reported -> no warning. Only manual 1 is named.
    assert len(rf["warnings"]) == 1
    assert "manual:1" in rf["warnings"][0] and "2026-02-15" in rf["warnings"][0] and "2026-06-30" in rf["warnings"][0]


def test_reference_is_latest_statement():
    # R = L = 2026-06-30 -> latest_reported null, no statement flows; manual 1 is before R -> silently out.
    rf = roll_forward(POSITIONS, MANUAL, D("2026-06-30"), D("2026-09-30"))
    # calls 30,000; dists 12,345.67; adjusted 1,100,000 + 30,000 - 12,345.67 = 1,117,654.33; unfunded 340,000 - 30,000
    assert rf["latest_reported"] is None and rf["warnings"] == []
    assert (rf["calls_since"], rf["distributions_since"]) == ("30000.00", "12345.67")
    assert rf["adjusted_nav"] == "1117654.33" and rf["unfunded_close"] == "310000.00"
    assert [f["source"] for f in rf["flows"]] == ["manual:2", "manual:3"]


def test_window_boundaries():
    # C = 2026-07-20: manual 2 dated exactly C counts, manual 3 (after C) does not.
    # A manual flow dated exactly L (2026-06-30) is inside that statement -> excluded and warned.
    flows = MANUAL + [man(6, "2026-06-30", "distribution", "500.00")]
    rf = roll_forward(POSITIONS, flows, D("2025-12-31"), D("2026-07-20"))
    assert rf["calls_since"] == "90000.00"            # 60,000 + 30,000
    assert rf["distributions_since"] == "65000.00"    # 25,000 + 40,000
    assert any("manual:6" in w for w in rf["warnings"]) and any("manual:1" in w for w in rf["warnings"])
    # C = R: nothing in (R, R], adjusted = reference NAV, unfunded unchanged.
    rf = roll_forward(POSITIONS, MANUAL, D("2025-12-31"), D("2025-12-31"))
    assert rf["flows"] == [] and rf["warnings"] == [] and rf["latest_reported"] is None
    assert rf["adjusted_nav"] == "1000000.00" and rf["unfunded_close"] == "400000.00"


def test_statements_after_close_are_ignored():
    # C = 2026-05-15: L = Q1 (Q2 is after C). Manual 1 (Feb) is on or before L -> excluded; nothing else in window.
    rf = roll_forward(POSITIONS, MANUAL, D("2025-12-31"), D("2026-05-15"))
    assert rf["latest_reported"]["as_of_date"] == "2026-03-31"
    assert (rf["calls_since"], rf["distributions_since"]) == ("60000.00", "25000.00")
    assert rf["adjusted_nav"] == "1035000.00"         # 1,000,000 + 60,000 - 25,000


def test_unfunded_mismatch_warning_tolerance():
    # Expected Q2 unfunded = 400,000 - 60,000 = 340,000. Off by exactly 1.00 -> fine; by 1.01 -> warning.
    ok = POSITIONS[:2] + [pos(3, "2026-06-30", "1100000.00", "339999.00", dists="40000.00")]
    assert roll_forward(ok, [], D("2025-12-31"), D("2026-09-30"))["warnings"] == []
    bad = POSITIONS[:2] + [pos(3, "2026-06-30", "1100000.00", "339998.99", dists="40000.00")]
    w = roll_forward(bad, [], D("2025-12-31"), D("2026-09-30"))["warnings"]
    assert len(w) == 1 and "339998.99" in w[0] and "340000.00" in w[0] and "1.01" in w[0]


def test_errors():
    with pytest.raises(ValueError):
        roll_forward(POSITIONS, [], D("2026-03-31"), D("2026-03-30"))
    with pytest.raises(LookupError):
        roll_forward(POSITIONS, [], D("2026-01-31"), D("2026-09-30"))


def test_reuploaded_statement_replaces_earlier_one():
    # Same as-of date twice: the higher id wins, its flows are not counted twice.
    dup = POSITIONS + [pos(9, "2026-03-31", "1080000.00", "340000.00", calls="60000.00", dists="25000.00", stmt=99)]
    rf = roll_forward(dup, [], D("2025-12-31"), D("2026-03-31"))
    assert rf["calls_since"] == "60000.00" and {f["source"] for f in rf["flows"]} == {"statement:99"}


def test_bid_standard():
    b = price_bid(rf_main(), "85")
    # price      = 1,000,000 * 85 / 100            = 850,000.00
    # settlement = 850,000 + 90,000 - 77,345.67    = 862,654.33
    # exposure   = 862,654.33 + 310,000            = 1,172,654.33
    # implied    = 862,654.33 / 1,012,654.33 * 100 = 1 - 150,000/1,012,654.33 = 1 - 0.1481256 -> 85.18744 -> 85.19
    assert b == {"pct_of_nav": "85", "price_at_reference": "850000.00", "settlement_price": "862654.33",
                 "total_exposure": "1172654.33", "discount_pct": "15", "implied_pct_of_adjusted_nav": "85.19"}


def test_bid_premium():
    b = price_bid(rf_main(), Decimal("105.5"))
    # price 1,055,000.00; settlement 1,055,000 + 12,654.33 = 1,067,654.33; discount 100 - 105.5 = -5.5
    # implied = 1 + 55,000/1,012,654.33 = 1 + 0.0543127 -> 105.43127 -> 105.43
    assert b["price_at_reference"] == "1055000.00" and b["settlement_price"] == "1067654.33"
    assert b["discount_pct"] == "-5.5" and b["implied_pct_of_adjusted_nav"] == "105.43"
    assert b["total_exposure"] == "1377654.33"      # 1,067,654.33 + 310,000


def test_bids_on_different_reference_dates_compare_by_implied():
    a = price_bid(rf_main(), "85")                                                        # Q4 2025 reference
    b = price_bid(roll_forward(POSITIONS, MANUAL, D("2026-06-30"), D("2026-09-30")), "84.96")  # Q2 2026 reference
    # b: price = 1,100,000 * 0.8496 = 934,560.00; settlement = 934,560 + 30,000 - 12,345.67 = 952,214.33
    #    implied = 1 - 165,440/1,117,654.33 = 1 - 0.1480243 -> 85.19757 -> 85.20
    # Lower headline % (84.96 < 85) but the better bid once both are on the adjusted NAV (85.20 > 85.19).
    assert b["settlement_price"] == "952214.33"
    assert (a["implied_pct_of_adjusted_nav"], b["implied_pct_of_adjusted_nav"]) == ("85.19", "85.20")
    assert Decimal(b["implied_pct_of_adjusted_nav"]) > Decimal(a["implied_pct_of_adjusted_nav"])


def test_zero_and_negative_adjusted_nav():
    small = [pos(1, "2025-12-31", "10000.00", "0.00"), pos(2, "2026-03-31", "0.00", "0.00", dists="10000.00")]
    rf = roll_forward(small, [], D("2025-12-31"), D("2026-03-31"))
    assert rf["adjusted_nav"] == "0.00"               # 10,000 - 10,000
    b = price_bid(rf, "50")
    # price 5,000.00; settlement 5,000 - 10,000 = -5,000.00; exposure -5,000 + 0; implied null
    assert b["implied_pct_of_adjusted_nav"] is None
    assert (b["price_at_reference"], b["settlement_price"], b["total_exposure"]) == ("5000.00", "-5000.00", "-5000.00")
    rf = roll_forward(small, [man(7, "2026-04-15", "distribution", "2000.00")], D("2025-12-31"), D("2026-04-30"))
    assert rf["adjusted_nav"] == "-2000.00"           # 10,000 - 12,000
    assert price_bid(rf, "50")["implied_pct_of_adjusted_nav"] is None


def test_rounding_half_up():
    # Money: 1000.125 -> 1000.13 (banker's rounding would give 1000.12).
    rf = roll_forward([pos(1, "2025-12-31", "1000.125", "0.005")], [], D("2025-12-31"), D("2026-01-31"))
    assert rf["nav_reference"] == "1000.13" and rf["unfunded_reference"] == "0.01"
    # Price: 10.01 * 50 / 100 = 5.005 -> 5.01.
    rf = {"nav_reference": "10.01", "calls_since": "0.00", "distributions_since": "0.00",
          "adjusted_nav": "10.01", "unfunded_close": "0.00"}
    assert price_bid(rf, "50")["price_at_reference"] == "5.01"
    # Implied: nav 100, calls 100 -> adjusted 200; pct 0.01 -> price 0.01, settlement 100.01;
    # 100.01 / 200 * 100 = 50.005 -> 50.01.
    rf = {"nav_reference": "100.00", "calls_since": "100.00", "distributions_since": "0.00",
          "adjusted_nav": "200.00", "unfunded_close": "0.00"}
    b = price_bid(rf, "0.01")
    assert b["settlement_price"] == "100.01" and b["implied_pct_of_adjusted_nav"] == "50.01"


@pytest.mark.parametrize("pct", ["0", "-1", "200.0001", "85.12345", "NaN", "Infinity"])
def test_bad_pct_rejected(pct):
    with pytest.raises(ValueError):
        price_bid(rf_main(), pct)


def test_pct_edges_accepted():
    assert price_bid(rf_main(), "200")["price_at_reference"] == "2000000.00"
    assert price_bid(rf_main(), "0.0001")["price_at_reference"] == "1.00"   # 1,000,000 * 0.000001
