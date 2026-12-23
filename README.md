# Secondaries Onboarding Hub

A small web app for a secondaries fund team. Fund administrators send capital account statements in their own
layouts; the hub learns each layout once, checks every row with coded rules, keeps the rows that fail in a queue
with the reason, and serves clean positions to the rest of the business over a REST API and signed webhooks. On
top of the loaded positions it prices a fund interest: NAV at a reference date rolled forward to closing with the
actual calls and distributions, and bids as a % of that NAV. Every decision goes to a hash-chained audit log.

| Portfolio | Mapping | Pricing |
|---|---|---|
| ![Portfolio](docs/screens/portfolio_1536x864.png) | ![Mapping](docs/screens/mapping_1536x864.png) | ![Pricing](docs/screens/pricing_1536x864.png) |

**2-minute walkthrough:** [demo/demo.mp4](demo/demo.mp4) (upload, mapping, exceptions, portfolio, pricing, audit).

Quick start (dev sign-in, sample statements in `samples/`):

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
HUB_DEV_LOGIN=1 .venv/Scripts/python -m uvicorn hub.main:app --port 8020
```

Every company, fund, LP and administrator name in `samples/`, the tests and the screenshots is invented.

## What it does

1. takes a `.csv`, `.xlsx` or text `.pdf` statement and the administrator's name (a PDF is read as a table, or
   as label/value lines such as "Ending Capital Balance 14,625,000.00", one row per investor statement),
2. suggests how its columns map to one standard schema (synonym table plus fuzzy match, or an LLM if a key is set;
   the LLM only ever sees the headers and up to 3 sample rows),
3. lets a person confirm the mapping, then saves it for that client and administrator so the next file loads
   without asking (a file uploaded by mistake can be discarded while it waits); if the administrator adds,
   drops or renames a column, the file stops, the hub says exactly what changed and carries the mapping over,
4. checks every row with coded rules (roll-forward, unfunded, quarter-end, currency, duplicates, negatives, parse),
5. keeps failed rows in an exceptions queue with the reason until someone resolves them with a note,
6. serves clean positions over a REST API and a signed webhook, per client tenant, behind login with roles,
7. writes every upload, mapping decision and resolution to a hash-chained audit log, with the request id,
   and lets an admin export it as a zip with a manifest,
8. lets an admin pause intake for a client, or require a second person for any mapping change,
9. prices a fund interest: reference-date NAV rolled forward to closing, bids as % of NAV, best first,
10. shows where any loaded figure came from: the file, sheet, row and cell, what the cell said, the rows around
    it, and the original file to download.

The UI: sidebar grouped into Work, View and Advanced (a floating bottom bar on a phone), Ctrl K quick actions, an
About sheet with a short tour, hold-to-confirm for "Confirm and load" and "Discard", and every page fits the window
with no page scroll (lists scroll in their card). Write buttons show a spinner and send one request however often
they are clicked. Screens at 646 x 742, 1536 x 864 and 390 x 844 are in `docs/screens/`.

## Run

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
HUB_DEV_LOGIN=1 .venv/Scripts/python -m uvicorn hub.main:app --port 8020
```

Open http://localhost:8020, sign in with any user and client name, pick a role.
`HUB_DEV_LOGIN=1` turns on the name-only sign-in; never set it in production.

Environment:

| Variable | Use |
|---|---|
| `HUB_DB` | SQLite file (default `hub.db`) |
| `HUB_DEV_LOGIN=1` | enable `POST /auth/dev-login` |
| `HUB_SESSION_SECRET` | cookie signing key; required (the server will not start without it) unless dev login is on |
| `HUB_HTTPS_ONLY=1` | with dev login, still mark the session cookie Secure (always Secure otherwise) |
| `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | turn on SSO (code flow with PKCE); not allowed together with dev login |
| `OIDC_TENANT_CLAIM` | required with SSO: the ID-token claim that names the client |
| `HUB_ALLOW_PRIVATE_WEBHOOKS=1` | let webhooks reach loopback/private addresses (local testing only; off by default) |
| `OIDC_REDIRECT_URI` | callback URL if the app sits behind a proxy |
| `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` | optional LLM mapping suggestions (OpenAI-compatible) |

Any of these can go in a `.env` file in the repo root (gitignored, `KEY=value` lines). The served app reads it at
start; a variable already set in the environment wins, and no value is ever logged.

## Load the samples

`samples/` holds files from invented administrators:

| File | Administrator | Layout | Broken on purpose |
|---|---|---|---|
| `larchwick_fund_services_2026Q2.csv` | Larchwick Fund Services | English headers, ISO dates, USD, `(1,234.00)` negatives | one roll-forward off by 25,000 (R1) |
| `brennwald_fondsverwaltung_2026Q2.csv` | Brennwald Fondsverwaltung | German headers, `;` separated, `dd.mm.yyyy`, EUR, decimal comma | a 15 May date (R3), an unfunded figure off (R2) |
| `saltmarsh_administration_2026Q1.xlsx` | Saltmarsh Administration | Excel dates and numbers, GBP | one row repeated (R5) |
| `larchwick_fund_services_2026Q3.csv` | Larchwick Fund Services | same layout as Q2 | nothing: loads with the saved mapping |
| `larchwick_fund_services_2026Q4.csv` | Larchwick Fund Services | "Ending NAV" renamed "Closing NAV", a fee column added | column drift: waits on Mapping with the old mapping carried over |
| `larchwick_fund_services_2026Q4.pdf` | Larchwick Fund Services | the Q4 CSV as a 2-page table PDF, header repeated on page 2 | nothing: same columns as the Q4 CSV, so its saved mapping applies |
| `harrowgate_partners_2026Q2_statement.pdf` | Harrowgate Partners | two investors' statement pages, label/value lines with leader dots, `(312,500.00)` and `USD 14,625,000.00` | Tallisford's ending balance has two digits swapped (R1, off by 9,000) |

The two PDFs are built by `scripts/make_pdf_samples.py` (reportlab, a dev dependency).

In the UI: Upload, type the administrator name, pick the file, Check and load, then hold Confirm and load on
the Mapping page (about a second; holding Space works too).
Upload the same administrator's next file and it loads straight away.

From a script:

```python
import httpx
c = httpx.Client(base_url="http://localhost:8020")
c.post("/auth/dev-login", json={"user": "ana", "tenant": "acme", "role": "analyst"})
r = c.post("/api/statements", data={"administrator": "Larchwick Fund Services"},
           files={"file": open("samples/larchwick_fund_services_2026Q2.csv", "rb")}).json()
if r["status"] == "needs_mapping":
    r = c.post(f"/api/statements/{r['id']}/mapping", json=r["suggestion"]).json()
print(r)  # {'id': 1, 'status': 'processed', 'positions': 7, 'exceptions': 1, ...}
```

## API

| Route | Role | Does |
|---|---|---|
| `GET /healthz` | | `{"ok": true}`, no sign-in (container health check) |
| `POST /auth/dev-login`, `GET /auth/me`, `POST /auth/logout` | | session |
| `GET /auth/login`, `GET /auth/callback` | | SSO |
| `GET /api/schema` | any | target fields |
| `POST /api/statements` | admin, analyst | upload (multipart `file`, `administrator`) |
| `GET /api/statements`, `GET /api/statements/{id}` | any | files, newest first; a waiting file carries `drift` (`administrator`, `added`, `removed`, `renamed` [`from`, `to`, `target`]) or null |
| `POST /api/statements/{id}/mapping` | admin, analyst | confirm mapping, save it, process (or `awaiting_approval` if two-person is on and it is not exactly the saved mapping, a first mapping included) |
| `POST /api/statements/{id}/discard` | admin, analyst | take a file waiting for mapping or approval out of the queue (409 otherwise); the same file can be uploaded again |
| `POST /api/statements/{id}/approve`, `/reject` | admin, analyst, not the one who changed it | `{"note"}` (needed to reject) |
| `GET /api/settings`, `PUT /api/settings` | any to read, admin to change | `{"intake_paused", "two_person_mapping"}` |
| `GET /api/positions?fund=` | any | clean rows, each with its `source_row` |
| `GET /api/positions/{id}/source`, `GET /api/exceptions/{id}/source` | any | where the row came from: file, sheet, `source_row`, per field `cell`, `column`, `header`, `raw`, `value`; the rows around it; for an exception its `problems` (404 for rows loaded before this existed, or when the stored file no longer has the row). For a PDF: `sheet` is "Page N", each field adds `page` and `bbox` ([x0, top, x1, bottom] in points), `cell` is `p1:16` (statement line) or `p2:r3c8` (table row and column), and `page_sizes` gives each page's size in points |
| `GET /api/statements/{id}/file` | any | the original file, byte for byte, as an attachment (audited `file_downloaded`); `filename*` keeps a non-ASCII name |
| `GET /api/statements/{id}/pages/{n}.png` | any | page n of a PDF statement as a PNG at most 1600 px wide (404 for another client, a non-PDF or no such page) |
| `GET /api/portfolio` | any | latest row per fund and LP |
| `GET /api/exceptions?status=open\|resolved` | any | failed rows |
| `POST /api/exceptions/{id}/resolve` | admin, analyst | close with a note |
| `POST/GET /api/webhooks`, `DELETE /api/webhooks/{id}` | admin | `statement.processed` and `statement.drift` events, `X-Hub-Signature-256` HMAC; public hosts only, https unless dev sign-in is on, one per URL (409), 5 per client |
| `GET /api/audit`, `GET /api/audit/verify` | any | own entries, whole-chain check |
| `GET /api/audit/export` | admin | zip: `audit.jsonl`, `verify.json`, `manifest.txt` (sha256 of each) |
| `GET /api/monitoring` | any | straight-through rate, median time to load, exceptions per administrator, rules fired, `drift_by_administrator` |
| `GET /api/rollforward?fund=&lp=&reference_date=&close_date=` | any | NAV at a reference date rolled forward to closing with actual calls and distributions; `reference_position_id` is the position the NAV came from |
| `POST /api/cashflows`, `GET /api/cashflows?fund=&lp=` | admin, analyst to add | call or distribution notices dated after the latest statement |
| `POST /api/bids`, `GET /api/bids?fund=&lp=` | admin, analyst to add | bid as % of NAV: price at reference, settlement price, total exposure, implied % of adjusted NAV; listed best first; the same bid twice is a 409 |

Every response carries `X-Request-ID`; errors are `{"detail", "request_id"}` with `detail` a plain sentence
("Add a note."); a body that fails validation also carries the raw `errors` list. Uploads, mapping confirms and
approvals answer 423 while intake is paused (requests already under way finish), an .xlsx that unpacks to more
than 5 MB answers 413, and a file with headers but no data rows, or a column name over 200 characters,
answers 422. A PDF answers 422 when it is password-protected, has more than 50 pages, has no text layer (a
scan), is not really a PDF, has no table or label/value lines, has a page side over 200 inches, unpacks to
more than 50 MB, or takes more than 10 seconds to read; while two PDFs are being read a third gets 503. The audit entry and webhook post for column drift list at most 50 names per list, with
`"truncated": true` and the full `counts` when cut; the statement itself keeps every name.

API docs (`/docs`, `/redoc`, `/openapi.json`) are served only with dev sign-in (`HUB_DEV_LOGIN=1`); a
production deployment has none.

Another client's object always answers 404.

Pricing (`docs/work_order_4.md`): a fund interest is a fund and an LP, matched ignoring case and extra spaces. Only
positions (rows that passed the rules) count. Money comes back as 2-dp strings rounded half-up; amounts and
`pct_of_nav` may be sent as JSON strings or numbers. A notice dated on or before the interest's latest statement is
refused (the statement already includes it).

Page links work: `http://localhost:8020/#exceptions` opens Exceptions (after sign-in if needed), and back and
forward move between pages.

## SSO

See `docs/sso_setup.md` for Microsoft Entra ID and Auth0.

## Deploy

Container: `docker build -t hub .` then run with `HUB_SESSION_SECRET` and the `OIDC_*` settings and a volume at
`/data`. Azure Container Apps: `infra/main.bicep` via `.github/workflows/release.yml`, one-time steps in
`docs/deploy_azure.md`.

## Verified

- CI (`.github/workflows/ci.yml`) runs the test suite and builds the container: it starts it with a `/data`
  volume, waits for the health check, checks `/healthz` and the CSP header on `/`, a non-root user, and no
  `.env`, `tests/` or `.git` in the image.
- SSO is tested end to end against node-oidc-provider, a real OpenID Certified provider, in CI. Entra ID and
  Auth0 themselves have not been tested.
- The Azure template and release workflow are written, not yet deployed.

## Tests

```
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest -q
```

The real-provider SSO test needs Node: `cd tests/idp && npm ci` once (it skips locally without it).
`requirements.txt` is runtime only; `requirements-dev.txt` adds pytest and Playwright. The browser tests in
`tests/test_ui_tabs.py` drive the installed Edge (same profile folder as the demo below) and skip when Playwright
or Edge is missing.

## Demo video

```
.venv/Scripts/python scripts/record_demo.py      # about 2.5 minutes, writes demo/demo.mp4
```

Starts the hub on a fresh temporary database, signs in, uploads the four samples (three mappings confirmed,
the Larchwick Q3 file loads straight away), uploads Larchwick Q4 (column drift: the banner, then confirm), the Harrowgate PDF statement, then Portfolio (with a row's Source panel, and a PDF figure boxed on its page), Exceptions (one resolved), Pricing (a bid on Larchwick Q2 rolled to Q3), Audit and `/docs`
(there because the demo runs with dev sign-in).
Needs Edge and ffmpeg on PATH; uses one fixed Edge profile folder, `cv-edge-profile` in the system temp folder
(set `HUB_EDGE_PROFILE` to use another; close any other Edge using it first). `--headed` to watch, `--speed 0.1` for a quick check run.

See `docs/architecture.md`, `docs/security_questionnaire.md` and `docs/runbook.md`. To report a security issue,
see `SECURITY.md`; to contribute, `CONTRIBUTING.md`.

## License

MIT, see `LICENSE`.
