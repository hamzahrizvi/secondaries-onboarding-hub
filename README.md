# Secondaries Onboarding Hub

Fund administrators send capital account statements in their own layouts. The hub:

1. takes a `.csv` or `.xlsx` statement and the administrator's name,
2. suggests how its columns map to one standard schema (synonym table plus fuzzy match, or an LLM if a key is set;
   the LLM only ever sees the headers and up to 3 sample rows),
3. lets a person confirm the mapping, then saves it for that client and administrator so the next file loads
   without asking,
4. checks every row with coded rules (roll-forward, unfunded, quarter-end, currency, duplicates, negatives, parse),
5. keeps failed rows in an exceptions queue with the reason until someone resolves them with a note,
6. serves clean positions over a REST API and a signed webhook, per client tenant, behind login with roles,
7. writes every upload, mapping decision and resolution to a hash-chained audit log.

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

## Load the samples

`samples/` holds three files from invented administrators:

| File | Administrator | Layout | Broken on purpose |
|---|---|---|---|
| `larchwick_fund_services_2026Q2.csv` | Larchwick Fund Services | English headers, ISO dates, USD, `(1,234.00)` negatives | one roll-forward off by 25,000 (R1) |
| `brennwald_fondsverwaltung_2026Q2.csv` | Brennwald Fondsverwaltung | German headers, `;` separated, `dd.mm.yyyy`, EUR, decimal comma | a 15 May date (R3), an unfunded figure off (R2) |
| `saltmarsh_administration_2026Q1.xlsx` | Saltmarsh Administration | Excel dates and numbers, GBP | one row repeated (R5) |
| `larchwick_fund_services_2026Q3.csv` | Larchwick Fund Services | same layout as Q2 | nothing: loads with the saved mapping |

In the UI: Upload tab, type the administrator name, pick the file, Upload, then Confirm on the Mapping tab.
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
| `POST /auth/dev-login`, `GET /auth/me`, `POST /auth/logout` | | session |
| `GET /auth/login`, `GET /auth/callback` | | SSO |
| `GET /api/schema` | any | target fields |
| `POST /api/statements` | admin, analyst | upload (multipart `file`, `administrator`) |
| `GET /api/statements`, `GET /api/statements/{id}` | any | files, newest first |
| `POST /api/statements/{id}/mapping` | admin, analyst | confirm mapping, save it, process |
| `GET /api/positions?fund=` | any | clean rows |
| `GET /api/portfolio` | any | latest row per fund and LP |
| `GET /api/exceptions?status=open\|resolved` | any | failed rows |
| `POST /api/exceptions/{id}/resolve` | admin, analyst | close with a note |
| `POST/GET /api/webhooks`, `DELETE /api/webhooks/{id}` | admin | `statement.processed` events, `X-Hub-Signature-256` HMAC; public hosts only, 5 per client |
| `GET /api/audit`, `GET /api/audit/verify` | any | own entries, whole-chain check |

Another client's object always answers 404.

Tab links work: `http://localhost:8020/#exceptions` opens Exceptions (after sign-in if needed), and back and
forward move between tabs.

## SSO

See `docs/sso_setup.md` for Microsoft Entra ID and Auth0.

## Tests

```
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest -q
```

`requirements.txt` is runtime only; `requirements-dev.txt` adds pytest and Playwright. The browser tests in
`tests/test_ui_tabs.py` drive the installed Edge and skip when Playwright or Edge is missing.

## Demo video

```
.venv/Scripts/python scripts/record_demo.py      # about 2 minutes, writes demo/demo.mp4
```

Starts the hub on a fresh temporary database, signs in, uploads the four samples (three mappings confirmed,
the Larchwick Q3 file loads straight away), then Portfolio, Exceptions (one resolved), Audit and `/docs`.
Needs Edge and ffmpeg on PATH; uses the fixed Edge profile folder `C:/Users/hrizvi/AppData/Local/Temp/cv-edge-profile`
(close any other Edge using it first). `--headed` to watch, `--speed 0.1` for a quick check run.

See `docs/architecture.md`, `docs/security_questionnaire.md` and `docs/runbook.md`.
