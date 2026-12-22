# Work order WO-4: reference-date roll-forward and bids as % of NAV

From: Product owner. Approved by: CEO, 22 Dec 2026. Branch `dev/wo-1`. Dev never merges.
Part A (pure maths, new files only) is built now by a second Dev. Part B (routes, audit, UI) is built by the
main Dev after WO-3 lands. A hidden acceptance suite is written from this contract.

## Why

A secondaries buyer prices a fund interest off the NAV at a **reference date** (a quarter end the
administrator reported), as a **% of that NAV**. Between the reference date and **closing**, the seller keeps
paying capital calls and receiving distributions, so the price is adjusted at closing: the buyer pays the
seller back for calls paid since the reference date, and the seller passes on distributions received since.
NAV is rolled forward with **actual cash flows only**, never with an estimated valuation change.

## Definitions (Decimal throughout, money rounded half-up to 2 dp only in the output)

For one fund interest (`fund_name`, `lp_name`, matched ignoring case and extra spaces), reference date `R`,
closing date `C` (`C >= R`, default today):

- `nav_reference`, `unfunded_reference`, `currency`: from the position (a row that passed the rules) whose
  `as_of_date` = `R`. None -> not found.
- Statement flows: every later position of the same interest with `R < as_of_date <= C` contributes
  a call of `period_contributions` and a distribution of `period_distributions`, both dated its `as_of_date`.
  Zero amounts are not listed.
- Manual flows (from capital call and distribution notices): `{date, type: call|distribution, amount > 0}`.
  One counts only if `R < date <= C` **and** `date` is after the latest position's `as_of_date` that is `<= C`
  (`L`). A manual flow dated on or before `L` is already inside that statement: it is excluded and named in
  `warnings`.
- `calls_since` = sum of counted calls; `distributions_since` = sum of counted distributions.
- `adjusted_nav` = `nav_reference + calls_since - distributions_since`.
- `unfunded_close` = `unfunded_reference - calls_since`.
- `latest_reported` = the position at `L` (`as_of_date`, `nav`, `unfunded`), or null when `L` = `R`.
- Warning when `latest_reported` exists and its `unfunded` differs from `unfunded_reference` minus the
  statement calls only by more than 1.00 (recallable distributions or an administrator error).

Bid at `pct` % of NAV (0 < pct <= 200, up to 4 dp):
- `price_at_reference` = `nav_reference * pct / 100`
- `settlement_price` = `price_at_reference + calls_since - distributions_since`
- `total_exposure` = `settlement_price + unfunded_close`
- `discount_pct` = `100 - pct` (negative means a premium)
- `implied_pct_of_adjusted_nav` = `settlement_price / adjusted_nav * 100`, 2 dp; null if `adjusted_nav <= 0`.
  This is what makes bids on different reference dates comparable.

## Part A (now, second Dev): `hub/pricing.py`, `tests/test_pricing.py`

Pure functions, no FastAPI, no SQL, no imports from `hub.main`:
- `roll_forward(positions: list[dict], manual_flows: list[dict], reference_date: date, close_date: date) -> dict`
  `positions` are the interest's rows (dicts with the canonical field names, `as_of_date` a `date`, money as
  `Decimal`, plus `id` and `statement_id`). Returns the response body below (money as 2-dp strings, dates ISO).
  Raises `LookupError` when there is no position at `R`, `ValueError` when `C < R`.
- `price_bid(rf: dict, pct) -> dict` taking the roll-forward result, returning the bid fields above.
- Tests: every definition above, with hand-computed numbers, including a manual flow excluded by a later
  statement, flows outside `(R, C]`, a negative/zero `adjusted_nav`, a premium bid, two bids on different
  reference dates compared by `implied_pct_of_adjusted_nav`, rounding half-up.

## Part B (after WO-3, main Dev): API, audit, UI

All tenant-scoped like the rest; another tenant's data is never visible (404 for its ids).
- `GET /api/rollforward?fund=&lp=&reference_date=YYYY-MM-DD&close_date=YYYY-MM-DD` (any role) ->
  `{"fund_name","lp_name","currency","reference_date","close_date","nav_reference","unfunded_reference",
  "calls_since","distributions_since","adjusted_nav","unfunded_close","latest_reported": {...}|null,
  "flows": [{"date","type","amount","source"}], "warnings": [str]}`. `source` is `"statement:<id>"` or
  `"manual:<id>"`; flows sorted by date. Missing fund or lp or reference_date -> 422; bad date -> 422;
  `C < R` -> 422; no position at `R` -> 404.
- `POST /api/cashflows` (admin, analyst) `{"fund_name","lp_name","date","type","amount","note"}` -> 201
  `{"id",...}`. 404 if the interest has no positions; 422 for type, amount <= 0, bad date, or a date on or
  before the interest's latest position (message names that statement date); 409 for an exact duplicate
  (same interest, date, type and amount). `GET /api/cashflows?fund=&lp=` lists them. Audited.
- `POST /api/bids` (admin, analyst) `{"fund_name","lp_name","reference_date","close_date","bidder","pct_of_nav"}`
  -> 201 with `id`, the inputs, and every bid field above, computed with the data at that moment and stored.
  Same 404/422 as roll-forward; `pct_of_nav` outside (0, 200] or more than 4 dp -> 422; `bidder` blank -> 422.
  `GET /api/bids?fund=&lp=` -> stored bids, best first (highest `implied_pct_of_adjusted_nav`, nulls last).
  Audited.
- UI: a **Pricing** page under View (same look as WO-3): pick the interest and reference date (from its
  available as-of dates) and closing date; a roll-forward waterfall (NAV at reference, + calls, - distributions,
  = adjusted NAV) with animated readouts and the unfunded at close; the flows list with their source;
  "Add notice" sheet for a manual flow (writers); a bid box (bidder, % of NAV) showing price at reference,
  settlement price, total exposure and implied % live as you type, saved with a click; the bids table best
  first. Fits 646 x 742 with no page scroll.
