# Public GitHub projects compared (22 Dec 2026)

R&D desk search with `gh search` and the web. Facts from `gh repo view` and each README; none of their code was
run, so feature claims are README-level.

## Closest projects

| Repo | Stars | What it does | Overlap with this hub |
|---|---|---|---|
| iyerbrah/handshake | 0 | Capital account statement review for fund-admin ops: PDF/XLSX read at known labels, every figure cites its page/box or sheet/cell and is highlighted in the source, roll-forward and unfunded checks, cross-document conflicts, append-only decisions enforced in the DB, contract-first OpenAPI, eval against ground truth, e2e test, prompt-injection sample | Closest. No tenants, sign-in, webhooks, saved per-administrator mappings or pricing |
| open-fund-notice/open-fund-notice | 6 | Open JSON Schema for capital calls, distributions and capital account statements, mapped to ILPA CC&D v2.0 (2025), Reporting and Performance templates; validator | A standard we could import and export |
| alexanderbparlo/fundlens | 0 | Claude extracts metrics from LPAs, PPMs and statements; flagged overrides | No coded rules or audit |
| aryan-Patel-web/Velocity-AI-Funds-PDF-to-Excel-Sheet | 7 | PE fund PDFs to Excel with pdfplumber and an LLM | No review step |
| sswnair/lp-secondaries-pricing | 0 | Secondaries pricing analytics (Takahashi-Alexander, calibrated discounts) | Analytics only |
| simogenna/private-markets-analytics | 0 | Cash-flow forecasts, NAV de-smoothing, PME, secondaries pricing grids | Library only |
| RNCDev/waypoint-coop | 1 | GP to LP data bus: append-only corrections (v1 to v2), signing, audit | Mock auth |
| UgnisSoftware/react-spreadsheet-import | 560 | Embeddable importer: sheet and header-row selection, column matching, grid edit | Generic, no fund rules |
| tableflowhq/csv-import | 1,787 | Embeddable importer with templates and i18n | Generic |
| importcsv/importcsv | 111 | AI column mapping from headers and samples, webhooks | Generic |

Verdict: nothing found does the whole flow (learn each administrator's layout once, coded fund rules, exceptions,
tenants and roles, SSO, signed webhooks, hash-chained audit, reference-date pricing).

## What we are missing, ranked

1. A source citation for every loaded figure (row, column, raw value) and a "view source" panel (~1 day).
2. PDF statements with a text layer, a person confirming (2-3 days).
3. Fix a value before it loads, keeping the original (~1 day).
4. Choose the sheet and header row for files with title rows or several tabs (0.5-1 day).
5. Mapping evaluation against labelled files in CI, heuristic vs LLM (0.5 day).
6. Versioned mappings with history and rollback; pairs with the drift alert (0.5 day).
7. Append-only audit enforced by SQLite triggers (~1 hour).
8. Open Fund Notice / ILPA import and export (1-2 days).
9. Conflict flags when two files give different figures for the same interest and date (~1 day).
10. A prompt-injection test: an instruction hidden in a header or cell must not change the mapping (~1 hour).
11. A committed OpenAPI document with a CI diff check and a generated client (0.5 day).
12. Bulk exception actions and undoing a load (0.5 day each).
13. Repo hygiene: LICENSE, SECURITY.md, CONTRIBUTING, docker-compose, a hosted demo (1-3 hours each).
14. Synonym lists editable in the UI (0.5 day).
15. A model price beside each bid (1-2 days; analytics, lower priority).
