# Work order WO-1: Secondaries Onboarding Hub

From: Product owner. To: Dev. Approved by: CEO (Hamzah), 22 Dec 2026.

Dev builds on branch `dev/wo-1`, runs its own tests, and hands back. Dev never merges to `main`.
A hidden acceptance suite (written separately from this contract, with data from an administrator
Dev has never seen) is the merge gate. Build to the contract, not to guesses about the tests.

## What it is

Fund administrators send each client capital account statements in their own format. The hub maps a
file's columns once to one canonical schema (a suggestion, then a person confirms), saves that mapping
per administrator so the next file loads without asking, checks the numbers with coded rules, keeps
failed rows in an exceptions queue with the reason, and serves clean positions over a REST API and a
webhook, per client tenant, behind login with roles. Every upload, mapping decision and resolution is
written to a hash-chained audit log.

## Stack (keep it small)

Python 3.14, FastAPI, SQLite (stdlib `sqlite3`), `openpyxl` for .xlsx, stdlib `csv`, `httpx`,
`itsdangerous` (signed session cookie via Starlette `SessionMiddleware`), `python-multipart`. No pandas,
no ORM, no front-end build step. Venv already exists at `.venv` with these installed. Do not add others
without a reason written in the hand-back.

## Package layout and test hooks (contract)

- Package `hub/`. `hub.main.create_app(db_path: str, dev_login: bool = False) -> FastAPI`.
  Each call gives a fresh, isolated app on that database file (tables created if missing).
  Module-level `app = create_app(os.environ.get("HUB_DB", "hub.db"), dev_login=os.environ.get("HUB_DEV_LOGIN") == "1")`.
- Outgoing webhooks go through `app.state.webhook_sender(url: str, body: bytes, headers: dict) -> None`.
  Default sends with httpx (timeout 5s, failures logged, never raise into the request). Tests replace it.
- `app.state.llm` is `None` unless env `LLM_API_KEY` is set. Tests run with no key, so the heuristic
  suggester is what they exercise.
- Seed files in `samples/` (see below). A `python -m hub.seed` command is optional.

## Auth, tenants, roles

- Roles: `admin`, `analyst`, `read_only`. Every user belongs to exactly one tenant (a client).
- `POST /auth/dev-login` JSON `{"user": str, "tenant": str, "role": str}` sets the session cookie and
  returns 200 `{"user","tenant","role"}`. Only exists when `dev_login=True`; otherwise 404.
  Invalid role -> 422.
- OIDC (authorization code flow with PKCE) when env `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`
  are set: `GET /auth/login` redirects to the IdP, `GET /auth/callback` validates the ID token
  (issuer, audience, expiry, signature against the IdP's JWKS, nonce) and maps claims: tenant from claim
  named by env `OIDC_TENANT_CLAIM` (default `tid`), role from the `roles` claim (first of admin, analyst,
  read_only found; default read_only). Not exercised by tests; keep it short and correct. If a JWT library
  is needed, `pyjwt[crypto]` is allowed: say so in the hand-back.
- `GET /auth/me` -> 200 `{"user","tenant","role"}` or 401. `POST /auth/logout` clears the session.
- Every `/api/*` route: no session -> 401. Wrong role -> 403. Another tenant's object -> 404 (never 403,
  never leak that it exists). All list endpoints return only the caller's tenant.
- Write routes (upload, confirm mapping, resolve exception) need `admin` or `analyst`.
  Webhook routes need `admin`. `read_only` can only GET.

## Canonical schema (one row per fund interest per statement)

Required: `fund_name` (str), `lp_name` (str), `as_of_date` (date), `currency` (ISO 4217 code),
`commitment`, `contributions` (cumulative paid-in), `distributions` (cumulative), `nav` (closing NAV),
`unfunded`, `opening_nav`, `period_contributions`, `period_distributions`, `period_gains`.
Optional: `recallable_distributions` (default 0).
All money fields are decimals; store as text or integer pence-style cents, never float arithmetic for checks
(use `decimal.Decimal`).

The full list of target names is returned by `GET /api/schema` -> `{"fields": [...], "required": [...]}`.

## Upload and mapping (contract)

`POST /api/statements` multipart: `file` (.csv or .xlsx, max 5 MB, else 413/415) and form field
`administrator` (free text, the administrator's name; mappings are saved per tenant + administrator).

- Same file bytes already uploaded by this tenant (sha256) -> 200 with the existing statement and
  `"duplicate_file": true`. Nothing is re-processed or double counted.
- Saved mapping for this tenant + administrator whose source columns are all present in the file ->
  processed straight away. 201 `{"id", "status": "processed", "positions": n, "exceptions": m,
  "duplicate_file": false}`.
- Otherwise 201 `{"id", "status": "needs_mapping", "headers": [...], "sample_rows": [first 3 rows as lists],
  "suggestion": {"mapping": {source_header: target_field or null}, "date_format": str, "decimal": "." or ",",
  "suggested_by": "llm" | "heuristic"}}`.

`GET /api/statements` (list, newest first) and `GET /api/statements/{id}` -> `{"id","administrator",
"filename","status","positions","exceptions","uploaded_by","uploaded_at", ...}`.

`POST /api/statements/{id}/mapping` JSON `{"mapping": {source_header: target_field or null},
"date_format": str, "decimal": "." | ","}`:
- Target fields must be from the schema, no target used twice, every required field mapped -> else 422
  with a message naming the problem.
- `date_format` is a Python `strptime` format, e.g. `%Y-%m-%d`, `%d/%m/%Y`, `%m/%d/%Y`, `%d-%b-%Y`.
- Saves the mapping for tenant + administrator (replacing any older one), processes the file,
  returns 200 like the processed upload response. Already processed -> 409.

Number parsing: strip spaces, currency symbols and thousands separators; `(1,234.00)` is negative;
with `decimal: ","` the comma is the decimal mark and `.` the thousands separator. A value that
does not parse -> the row becomes an exception (`R0_parse`), it does not crash the upload.

## Validation rules (coded, no AI). Row fails -> exception, never silently dropped

Tolerance for money checks: absolute difference <= 1.00.
- `R0_parse`: a required field is missing, blank or does not parse.
- `R1_roll_forward`: `opening_nav + period_contributions - period_distributions + period_gains` = `nav`.
- `R2_unfunded`: `commitment - contributions + recallable_distributions` = `unfunded`.
- `R3_quarter_end`: `as_of_date` is 31 Mar, 30 Jun, 30 Sep or 31 Dec.
- `R4_currency`: currency is one of USD EUR GBP CHF JPY CAD AUD SEK NOK DKK SGD HKD.
- `R5_duplicate`: same (`fund_name`, `lp_name`, `as_of_date`) already seen earlier in this file, or already
  a position for this tenant from another statement. The first one wins; later ones are exceptions.
- `R6_negative`: `commitment`, `contributions`, `distributions` or `nav` below zero.
A row is checked against every rule; an exception lists every rule it broke.

## Read API

- `GET /api/positions` optional `?fund=` filter -> list of `{"id","statement_id","fund_name","lp_name",
  "as_of_date" (ISO), "currency", "commitment", "contributions", "distributions", "nav", "unfunded", ...}`
  Money as strings with 2 decimals (e.g. `"1250000.00"`).
- `GET /api/portfolio` -> latest position per (fund_name, lp_name):
  `[{"fund_name","lp_name","currency","commitment","nav","unfunded","as_of_date"}]`.
- `GET /api/exceptions` optional `?status=open|resolved` -> `[{"id","statement_id","row_number"
  (1-based data row, header excluded),"rules": [codes],"reasons": [plain sentences],"raw": {source_header: value},
  "status": "open"|"resolved","resolution_note"}]`.
- `POST /api/exceptions/{id}/resolve` JSON `{"note": str (required, non-empty)}` -> 200, status resolved.
  Already resolved -> 409.

## Webhooks

- `POST /api/webhooks` JSON `{"url": "https://..."}` (http or https only, else 422) -> 201
  `{"id","url","secret"}`. The secret is shown once. `GET /api/webhooks` lists them without secrets.
  `DELETE /api/webhooks/{id}` -> 204.
- When a statement is processed, each of the tenant's webhooks gets a POST with JSON body
  `{"event": "statement.processed", "statement_id", "tenant", "positions", "exceptions"}` and header
  `X-Hub-Signature-256: sha256=<hex HMAC-SHA256 of the raw body with the webhook secret>`.
  Never sent to another tenant's webhook.

## Audit log

- Hash-chained, append-only: reuse the pattern from `agent-payments-desk/desk/audit.py`
  (each row stores prev_hash and hash = sha256(prev_hash + canonical JSON of the row)).
- Logged: login, upload, duplicate file, mapping suggested, mapping confirmed (with the mapping),
  statement processed, exception resolved, webhook created/deleted/sent/failed. Actor = `user:<name>`.
- `GET /api/audit` (any role, own tenant only) -> list of entries.
  `GET /api/audit/verify` -> `{"ok": bool, "events": n, "broken_at": id or null}`.
  The chain is global (one chain for all tenants) but each tenant only sees its own entries; verify walks
  the whole chain.

## Samples (`samples/`)

Three invented administrators, each with its own headers, date format and currency, 6 to 10 rows each,
and in each file at least one row that breaks a rule (a roll-forward that is off, a non-quarter-end date,
a duplicate). One file as .xlsx. All names invented; no real firms.

## UI (`hub/static/index.html`, plain HTML/CSS/JS, served at `/`)

Side tabs: Upload, Mapping, Portfolio, Exceptions, Audit. Short labels (2 to 3 words) with thin outline
icons, explanations on hover, no "demo/prototype" text, no browser alert/confirm. Each tab fits a
646 x 742 pane with no page scroll (tables scroll inside their card). Mapping tab: one row per source
column with a dropdown of targets pre-filled from the suggestion, the sample values beside it, and a
confirm button. Exceptions tab: the rule codes as small pills with the reason on hover, a resolve box.
Dark navy theme, one card style, Inter or system font. Login: dev-login form (user, tenant, role) when
enabled, else a "Sign in with SSO" button.

## Documents (`docs/`)

- `architecture.md`: a Mermaid diagram plus half a page.
- `security_questionnaire.md`: 15 to 20 short questions a bank would ask, answered honestly for this app
  (say plainly what is not done, e.g. no SOC 2, no pen test, SQLite at rest not encrypted).
- `runbook.md`: "a statement failed validation, what to do", and "a client's administrator changed its columns".

## Also

- `Dockerfile` (python slim, uvicorn on 8000) and `.github/workflows/ci.yml` (pytest).
- `README.md`: what it does, how to run (`HUB_DEV_LOGIN=1 .venv/Scripts/python -m uvicorn hub.main:app --port 8020`),
  how to load the samples.
- Dev's own tests in `tests/`, one per rule at least, plus tenancy and roles.

## Hand-back

Commit on `dev/wo-1`, then report: files, test result (exact counts), any added dependency, anything in
this contract you could not do or did differently.
