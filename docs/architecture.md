# Architecture

```mermaid
flowchart LR
    U[Analyst browser<br/>index.html + app.js + app.css] -- session cookie --> API
    IdP[Client IdP<br/>OIDC + PKCE] -. ID token .-> API
    subgraph API[FastAPI app, hub/main.py]
        MW[Request id + security headers] --> A[Auth, roles, idle sign-out<br/>tenant from session]
        A --> UP[Upload<br/>pause check, zip size, sha256 dedupe]
        UP --> SUG[Mapping suggestion<br/>synonyms + difflib, or LLM]
        SUG --> MAP[Confirmed mapping<br/>saved per tenant + administrator]
        MAP -- not the saved one, two-person on --> APR[Awaiting approval<br/>another account approves]
        APR --> RUN
        UP -- known administrator --> RUN
        MAP --> RUN[Row checks R0-R6<br/>hub/ingest.py]
        RUN --> POS[(positions)]
        RUN --> EXC[(exceptions)]
        RUN -- paused --> HELD[(held hooks)]
        AUD[Audit log<br/>hash chain, hub/audit.py]
    end
    RUN -- submit, return --> POOL[Webhook pool<br/>16 workers, 5 in flight per client,<br/>5 s wall clock, HMAC-SHA256]
    HELD -- intake resumed --> POOL
    SUG -. headers + 3 sample rows .-> LLM[(Optional LLM)]
    POS --> R[REST read API]
    POOL --> C[Client system]
    UP & MAP & APR & RUN & EXC & POOL --> AUD
    API --- DB[(SQLite file)]
```

One FastAPI process with one SQLite file. Four small modules: `main.py` (routes, auth, processing),
`ingest.py` (file reading, mapping suggestion, number and date parsing, rules), `audit.py` (hash chain) and
`oidc.py` (SSO). No ORM, no front-end build: the UI is one static HTML page with one script and one style
sheet (no inline code, so the CSP needs no `unsafe-inline`), calling the same API. The served app reads a
`.env` next to the code at start; apps built by `create_app()` in tests read the real environment only.

**Flow.** An upload is hashed; the same bytes from the same client return the earlier statement and nothing
is loaded twice. If the client has a saved mapping for that administrator and the file's headers are the
ones it was confirmed with (as a set, case and spaces aside), the file is processed at once. If the headers
differ, that is column drift (WO-7): the hub records what was added, removed and renamed, carries the saved
mapping over, audits `column_drift`, posts `statement.drift` to the webhooks and waits. With no saved mapping
the hub stores the file, suggests a mapping and waits. The
suggester never sees more than the headers and three rows, and whatever it returns is filtered to known
target fields. A person confirms; the mapping is validated (known targets, no target twice, every required
field mapped, a real `strptime` format) and saved, replacing the old one.

**Source of a figure (WO-8).** Each position and exception records its source row (the row number Excel shows,
blank rows above the header counted; for CSV the record number), and each processed statement keeps the
mapping, date format and decimal mark it was processed with. The source endpoints read the stored file again,
outside the lock, to show the cell, its raw text and the rows around it, so a later change to the saved mapping
never moves where an old figure points.

**PDF statements (WO-9).** `ingest.grid` reads a `.pdf` with pdfplumber into the same grid shape, so mapping,
saved mappings, drift, rules and exceptions need no PDF code. A page whose first ruled table has a first row of
4+ filled cells makes it a table PDF (later pages' tables with the same header are appended, a repeated header
row is dropped); otherwise each text line ending in a value (after a colon, a date, or a money amount) is a
label/value pair, and a page that starts with the first statement's first label again starts the next row.
The grid also carries each cell's page, line or row/column and box, which the source endpoints return, and
the Source panel draws over a PNG of the page. PDFs are only ever opened in `hub/pdfwork.py`'s child
processes (a fresh `python -c` per job, killed after 10 s, two at a time, 1 GB on Linux, 50 MB of decoded streams): the upload
stores the parsed grid as JSON on the statement (`pdf_grid_json`), which confirm, approve and the source
endpoints use, and each rendered page PNG is kept in `page_images`.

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

**Webhooks.** Processing a file hands one job per webhook to a separate thread pool and returns; no request
thread ever waits on a receiver. A worker sends (5 second wall clock, headers included, body never read),
then takes the lock only to write `webhook_sent` or `webhook_failed`. Each client may have 5 jobs queued or
running; beyond that a send is skipped and logged, so one client's slow receivers fill at most 5 of the 16
workers. While a client's intake is paused, payloads wait in `held_hooks`, one row per webhook that existed
then. On resume they go out as slots allow, and each finished send hands its slot straight to the oldest held
row, so a held event waits for room but is never skipped.

**Request ids.** Middleware gives every request an id, returns it in `X-Request-ID` and error bodies, and puts it
in a context variable that the audit writer adds to each entry (and into the entry's hash).

**Pricing.** `hub/pricing.py` is pure Decimal maths with no I/O. The routes gather one interest's positions
(fund and LP matched ignoring case and extra spaces) and its manual notices from the `cashflows` table, call
`roll_forward` and `price_bid`, and pass their half-up 2-dp strings through unchanged. A saved bid is stored
whole in `bids` as computed at that moment, so later notices or statements do not rewrite it. Adding a notice
and saving a bid are audited (`cashflow_added`, `bid_saved`). An interest's rows are filtered in Python; normalised
key columns with an index are the step up if one client holds many thousands of positions.

**Parsing outside the lock.** Upload, confirm and approve read the file and check every row before taking the
lock, then take it only for the duplicate rule and the inserts (re-checking the statement's state first).
Parsing is CPU work that holds the GIL, so the GIL switch interval is set to 0.5 ms: another client's request
then waits milliseconds, not the length of the parse. A worker process for parsing is the step up.

**Limits.** One process-wide lock serialises database work; it is released as soon as a handler returns.
That is fine for a handful of analysts; the step up is Postgres with row-level tenancy and a job queue for
processing and webhooks. Three clients with slow receivers at once would fill 15 of the 16 webhook workers.
