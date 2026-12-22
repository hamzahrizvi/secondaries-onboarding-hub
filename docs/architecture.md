# Architecture

```mermaid
flowchart LR
    U[Analyst browser<br/>hub/static/index.html] -- session cookie --> API
    IdP[Client IdP<br/>OIDC + PKCE] -. ID token .-> API
    subgraph API[FastAPI app, hub/main.py]
        A[Auth and roles<br/>tenant from session] --> UP[Upload<br/>sha256 dedupe]
        UP --> SUG[Mapping suggestion<br/>synonyms + difflib, or LLM]
        SUG --> MAP[Confirmed mapping<br/>saved per tenant + administrator]
        UP -- known administrator --> RUN
        MAP --> RUN[Row checks R0-R6<br/>hub/ingest.py]
        RUN --> POS[(positions)]
        RUN --> EXC[(exceptions)]
        RUN --> WH[Webhook sender<br/>HMAC-SHA256]
        AUD[Audit log<br/>hash chain, hub/audit.py]
    end
    SUG -. headers + 3 sample rows .-> LLM[(Optional LLM)]
    POS --> R[REST read API]
    WH --> C[Client system]
    UP & MAP & RUN & EXC & WH --> AUD
    API --- DB[(SQLite file)]
```

One FastAPI process with one SQLite file. Four small modules: `main.py` (routes, auth, processing),
`ingest.py` (file reading, mapping suggestion, number and date parsing, rules), `audit.py` (hash chain) and
`oidc.py` (SSO). No ORM, no front-end build: the UI is one static HTML page that calls the same API.

**Flow.** An upload is hashed; the same bytes from the same client return the earlier statement and nothing
is loaded twice. If the client has a saved mapping for that administrator and every mapped column is in
the file, the file is processed at once. Otherwise the hub stores the file, suggests a mapping and waits. The
suggester never sees more than the headers and three rows, and whatever it returns is filtered to known
target fields. A person confirms; the mapping is validated (known targets, no target twice, every required
field mapped, a real `strptime` format) and saved, replacing the old one.

**Checks.** Every row is parsed with `Decimal` (never float) and checked against all rules, R0 to R6, with a
1.00 tolerance on money checks. A row that breaks anything goes to `exceptions` with every rule code, a plain
reason per problem and the raw cells; it is never dropped. Clean rows go to `positions`. Duplicates (R5)
look at earlier rows in the same file and at this client's loaded positions, never at other clients.

**Tenancy.** Every table carries `tenant`, every query filters on the session's tenant, and a lookup of another
client's object answers 404 as if it did not exist. Roles: `admin` (everything), `analyst` (upload, map,
resolve), `read_only` (GET only).

**Audit.** Each entry stores the previous entry's hash and `sha256(prev_hash + canonical JSON of the entry)`.
One chain for all clients; each client reads its own entries; verify walks the whole chain and also checks
the autoincrement counter so removed newest entries are caught.

**Limits.** One process-wide lock serialises database work; it is released as soon as a handler returns.
Webhooks go out afterwards as background tasks, each with a 5 second total deadline, so a slow receiver never
holds the lock. That is fine for a handful of analysts; the step up is Postgres with row-level tenancy and a
job queue for processing and webhooks.
