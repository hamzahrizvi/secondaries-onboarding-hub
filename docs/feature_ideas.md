# Feature ideas that would set the hub apart

From the R&D/Marketing desk, 22 Dec 2026. Sources are mostly vendor marketing pages; "competitor lacks it" means it
was not found on their public pages, not a confirmed absence. Not built: these are suggestions for the CEO.

Tangible Markets (tangible.markets; not tangible.co, a design agency) runs secondary liquidity for private-fund
positions held through wealth channels: recurring auctions, a matching service and NAV lending, 100+ buyers
(press, e.g. investmentnews.com on iCapital's strategic stake, Sep 2025). Every position it lists has to be priced
off a NAV at a reference date plus cash flows since. That intake step is where this hub fits.

| # | Feature | Why it stands out | Effort |
|---|---|---|---|
| 1 | Reference-date roll-forward: NAV at the reference date, calls and distributions since, unfunded at close; settlement price = price at reference + calls - distributions | Ingestion vendors (Canoe, Arch, Carta, MSCI) stop at monitoring; none showed deal-settlement maths (altss.com/glossary/secondary-pricing) | ~1 day |
| 2 | Bid as % of NAV: enter a bid, see discount, price and total exposure (price + unfunded); bids on different reference dates made comparable | Direct fit to Tangible's auctions | ~0.5 day |
| 3 | Seller onboarding pack: per position, JSON/PDF with commitment, reference NAV, cash flows since, unfunded, data-quality flags and source file | Tangible's own intake step; not found for sale | 1-2 days |
| 4 | Drill to the source cell: click any figure, see file, sheet, row, column, raw value and mapping version | Chronograph claims document-level; Canoe has no documented cell-level equivalent | ~1 day |
| 5 | Column-drift alert: when an administrator's headers change, auto-load stops, the diff is shown and a person re-confirms | No public mention found elsewhere (unverified) | ~1 day |
| 6 | ILPA 2025 template mapping: tag schema fields with ILPA names, show coverage, export ILPA-shaped CSV | ILPA Reporting/Performance templates apply from Q1 2026 data (bdo.com) | ~2 days |
| 7 | Reconciliation across sources: same position from administrator, GP notices and custodian, breaks explained | Cobalt LP claims it but is closed | ~2 days |
| 8 | Data-quality score per administrator and per client: rule pass rate, days late after quarter end, drift count, open exceptions | Not seen anywhere; a ready onboarding scorecard for a forward-deployed engineer | ~1 day |
| 9 | PDF statement extraction with a person confirming (pdfplumber; LLM sees headers and sample rows only) | Crowded (Canoe, Arch, Allvue, MSCI); edge is privacy and the confirm step only | 2-3 days |
| 10 | SFTP or email drop folder into the same pipeline | Table stakes (Arch, MSCI) | 1-2 days |

Don't build: estimating a lagged NAV from public-market moves. PGIM found it about as accurate as not rolling
forward for private equity. Roll forward with actual cash flows only.

Recommended next three: 1 + 2 together (the pricing story), 5 (cheap and it protects the saved-mapping promise),
4 (the lineage answer to "where did this number come from?").
