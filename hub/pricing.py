"""WO-4 Part A: reference-date NAV roll-forward and bids as % of NAV. Pure functions, Decimal throughout."""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
TOLERANCE = Decimal("1.00")


def _dec(v) -> Decimal:
    return v if isinstance(v, Decimal) else Decimal(str(v))


def _day(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v))


def _money(d: Decimal) -> str:
    # Half-up (away from zero on .5), only ever applied to output.
    return str(d.quantize(CENT, ROUND_HALF_UP))


def roll_forward(positions: list[dict], manual_flows: list[dict], reference_date: date, close_date: date) -> dict:
    R, C = reference_date, close_date
    if C < R:
        raise ValueError(f"close_date {C.isoformat()} is before reference_date {R.isoformat()}")
    # One position per as-of date; a re-uploaded statement (higher id) replaces the earlier one.
    by_date: dict[date, dict] = {}
    for p in sorted(positions, key=lambda p: p.get("id") or 0):
        by_date[_day(p["as_of_date"])] = p
    ref = by_date.get(R)
    if ref is None:
        raise LookupError(f"no position at {R.isoformat()}")
    nav_ref, unf_ref = _dec(ref["nav"]), _dec(ref["unfunded"])
    L = max(d for d in by_date if d <= C)  # >= R, since R itself is in by_date

    flows: list[dict] = []  # (date, type, Decimal amount, source)
    stmt_calls = Decimal(0)
    for d in sorted(by_date):
        if R < d <= C:
            p = by_date[d]
            calls, dists = _dec(p["period_contributions"]), _dec(p["period_distributions"])
            stmt_calls += calls
            src = f"statement:{p.get('statement_id')}"
            if calls:
                flows.append({"date": d, "type": "call", "amount": calls, "source": src})
            if dists:
                flows.append({"date": d, "type": "distribution", "amount": dists, "source": src})

    warnings: list[str] = []
    for f in sorted(manual_flows, key=lambda f: _day(f["date"])):
        d, typ, amt = _day(f["date"]), f["type"], _dec(f["amount"])
        if typ not in ("call", "distribution"):
            raise ValueError(f"manual flow type must be call or distribution, got {typ!r}")
        if not R < d <= C:
            continue
        if d <= L:
            warnings.append(f"Manual {typ} of {_money(amt)} on {d.isoformat()} (manual:{f.get('id')}) is on or before "
                            f"the {L.isoformat()} statement, which already includes it; excluded.")
            continue
        flows.append({"date": d, "type": typ, "amount": amt, "source": f"manual:{f.get('id')}"})
    flows.sort(key=lambda f: f["date"])  # stable: statement flows before manual ones on the same day

    calls_since = sum((f["amount"] for f in flows if f["type"] == "call"), Decimal(0))
    dists_since = sum((f["amount"] for f in flows if f["type"] == "distribution"), Decimal(0))

    latest = None
    if L != R:
        lp = by_date[L]
        latest = {"as_of_date": L.isoformat(), "nav": _money(_dec(lp["nav"])), "unfunded": _money(_dec(lp["unfunded"]))}
        expected = unf_ref - stmt_calls
        diff = abs(_dec(lp["unfunded"]) - expected)
        if diff > TOLERANCE:
            warnings.append(f"Reported unfunded {_money(_dec(lp['unfunded']))} at {L.isoformat()} differs from "
                            f"{_money(expected)} (unfunded at reference minus statement calls) by {_money(diff)}: "
                            f"check recallable distributions or the administrator's figures.")

    return {
        "fund_name": ref.get("fund_name"),
        "lp_name": ref.get("lp_name"),
        "currency": ref.get("currency"),
        "reference_date": R.isoformat(),
        "close_date": C.isoformat(),
        "nav_reference": _money(nav_ref),
        "unfunded_reference": _money(unf_ref),
        "calls_since": _money(calls_since),
        "distributions_since": _money(dists_since),
        "adjusted_nav": _money(nav_ref + calls_since - dists_since),
        "unfunded_close": _money(unf_ref - calls_since),
        "latest_reported": latest,
        "flows": [{**f, "date": f["date"].isoformat(), "amount": _money(f["amount"])} for f in flows],
        "warnings": warnings,
    }


def price_bid(rf: dict, pct) -> dict:
    p = _dec(pct)
    if not p.is_finite() or not 0 < p <= 200 or p != p.quantize(Decimal("0.0001")):
        raise ValueError("pct_of_nav must be above 0, at most 200, with at most 4 decimal places")
    nav = _dec(rf["nav_reference"])
    calls, dists = _dec(rf["calls_since"]), _dec(rf["distributions_since"])
    adjusted = _dec(rf["adjusted_nav"])
    price = nav * p / 100
    settlement = price + calls - dists
    implied = None if adjusted <= 0 else str((settlement / adjusted * 100).quantize(CENT, ROUND_HALF_UP))
    return {
        "pct_of_nav": str(p),
        "price_at_reference": _money(price),
        "settlement_price": _money(settlement),
        "total_exposure": _money(settlement + _dec(rf["unfunded_close"])),
        "discount_pct": str(100 - p),
        "implied_pct_of_adjusted_nav": implied,
    }
