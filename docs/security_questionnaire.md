# Security questionnaire

Short answers to what a bank's vendor review usually asks, for this version of the hub.

1. **Do you hold SOC 2 or ISO 27001?** No. No audit has been done.
2. **Has the application been penetration tested?** No. No external test yet.
3. **How do users sign in?** SSO through one OIDC identity provider per deployment (authorization code flow
   with PKCE). The ID token's RS256 signature is checked against the IdP's published keys, plus issuer, audience,
   expiry, nonce, and `nbf`/`iat` when present. The IdP's discovery document must name the same issuer as
   `OIDC_ISSUER` or sign-in is refused. A name-only dev sign-in exists for local use only: it is off unless
   `HUB_DEV_LOGIN=1`, and the app will not start with dev sign-in and OIDC both configured. The flow is tested
   end to end against a local mock provider (`tests/test_sso.py`), not yet against a real Entra or Auth0 tenant.
4. **MFA?** Whatever the client's IdP enforces. The hub has no passwords of its own.
5. **How are clients kept apart?** The client (tenant) comes from one explicit ID-token claim named by
   `OIDC_TENANT_CLAIM`; there is no default, and SSO will not start without it. A token without that claim is
   refused. The role comes from the `roles` claim, matched exactly (a single string is treated as one role).
   Every row carries a tenant, every query filters on the signed-in user's tenant, and another client's object
   answers 404. Tests cover this. It is one shared database, not one per client.
6. **What roles exist?** admin, analyst, read_only. read_only can only read; only admin manages webhooks,
   settings and the audit export. Two controls an admin can switch on per client (both off by default):
   *two people for mapping changes*, where every mapping confirm waits as `awaiting_approval` until a different
   account approves or rejects it, except a confirm identical to the administrator's saved mapping. That
   includes the first mapping for a new administrator, so renaming the administrator is no way round it.
   "Different" compares account ids, not display names: the OIDC issuer and `sub`, or for dev sign-in the name
   trimmed and lower-cased. The audit entry has both names and both ids. An admin can switch two-person
   approval off at any time; the switch is audited (`two_person_mapping_off`) but takes effect at once, so this
   control guards against an analyst, not against an admin. *Pause intake* stops loading: uploads, mapping
   confirms and approvals answer 423 (rejecting a waiting mapping still works). The pause applies to requests
   that start after it: an upload already being read when the pause is switched on finishes and loads, and
   its webhook events are held, each for the webhooks that existed at that moment, and sent when intake resumes. A held event is never skipped for the five-send
   limit: it waits until a send finishes.
7. **Is data encrypted at rest?** No. SQLite is a plain file. Disk encryption of the host is the only cover today.
8. **Is data encrypted in transit?** Only if it is deployed behind TLS; the app itself serves plain HTTP.
   Set `HUB_HTTPS_ONLY=1` so the session cookie is only sent over https. Every response carries
   `Content-Security-Policy` (scripts and styles from the app itself only, no inline script or style, no
   framing), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and a
   `Permissions-Policy` that turns off camera, microphone and geolocation. The API docs (`/docs`, `/redoc`,
   `/openapi.json`) exist only with dev sign-in, where `/docs` gets a looser policy because Swagger UI loads
   from jsDelivr and runs one inline script; a production deployment serves no docs and has no CSP exception.
   No HSTS header: set it at the TLS proxy.
9. **What data is stored?** Uploaded statement files (kept in full), parsed positions, exceptions with raw
   cells, mappings, webhook URLs and secrets, and the audit log. Fund and LP names and amounts; no personal
   data beyond user names from the IdP.
10. **Is client data sent to an AI model?** Only if an LLM key is configured, and then only the column headers
    and up to three sample rows of a file with an unknown layout. With no key, nothing leaves the app. The
    model's answer is only a suggestion; a person confirms the mapping and the checks are plain code. The key
    can sit in a `.env` file next to the code (gitignored); the served app reads it at start, a variable already
    set in the environment wins, and values are never logged.
11. **Are the validation rules AI-driven?** No. All seven rules are coded with `Decimal` arithmetic.
12. **Is there an audit trail?** Yes: sign-ins and sign-outs (including idle and 8-hour sign-outs), downloads of an
    original file (`file_downloaded`), uploads
    (including rejected ones with the reason), duplicate files, mapping suggestions, confirmations, submissions,
    approvals and rejections, processing, resolutions, settings changes, exports and webhook events, with the
    user and the request id of the call that caused it. An admin can download the client's entries as a zip
    (`audit.jsonl`, the chain check `verify.json`, and `manifest.txt` with the sha256 of each); the download is
    itself logged. Each entry's hash covers its id, its content, its request id and the previous entry's hash, and ids must run
    without gaps, so an edited entry or a deleted one (including the newest, even after later writes) is
    detected by `GET /api/audit/verify`. Clients see only their own entries; only an admin sees the size of
    the global chain. The database refuses any UPDATE or DELETE on the audit table, and any insert onto an
    existing entry's id (which is how INSERT OR REPLACE would rewrite one), with triggers, so editing it takes a
    schema change first. It is still tamper-evident, not tamper-proof: someone who can change the
    database schema could drop the triggers and rewrite the whole chain, and the latest hash is not yet
    published anywhere outside the app.
13. **How are webhooks secured?** Each webhook gets its own random secret, shown once; every POST carries an
    HMAC-SHA256 of the body in `X-Hub-Signature-256`. The secret is stored in plain text in the database (it has
    to be, to sign). Only http/https URLs to public addresses are accepted: a host that resolves to a loopback,
    private, link-local or reserved address is refused when the webhook is created and again before each send,
    and redirects are not followed. A host could still change its DNS between the check and the connection
    (DNS rebinding); that is not closed yet. At most 5 webhooks per client. Sends never run on a request thread:
    the request hands them to a separate pool of 16 workers and returns. Each send has a 5 second wall-clock
    deadline that covers the response headers too (a timer shuts the socket, so a receiver that dribbles bytes
    is cut off), and the response body is never read. At most 5 sends per client are queued or running; more
    are skipped and logged as `webhook_skipped`, so one client's slow receivers cannot hold up another client's
    hooks or any API call. Logs and the audit trail record only the scheme and host, never the path or
    query. **Known gap: no replay protection.** The signed body has no timestamp or nonce, so a captured
    delivery can be replayed to the receiver; receivers should de-duplicate on `statement_id`.
14. **How are uploads handled?** .csv and .xlsx only, 5 MB cap, read with the stdlib csv module and openpyxl in
    read-only mode (no macros run). A spreadsheet's own size declaration is ignored; at most 200 columns and
    50,000 rows are read, a column name may be up to 200 characters, and anything over that, an unreadable file or an oversized CSV field is refused with
    422. Before an .xlsx is opened, the sizes its zip members declare are added up: over 5 MB unpacked is
    refused with 413 (a capital account statement is a few hundred rows; Python's zip reader never inflates a
    member past its declared size), and a damaged zip with 422. A file near that limit parses in under a
    second. Files are parsed and their rows checked before the database lock is taken, never under it, so
    another client's requests are not held up by someone else's upload, confirm or approval. Every refused upload (413, 415, 422, and 423 while intake is paused) is written to the audit log. The 5 MB check happens after the
    upload is received, so a request size limit at the proxy is still needed.
    PDFs (WO-9) are read with pdfplumber (pdfminer.six underneath; text and ruling lines only, no scripts, forms
    or embedded files are run or opened), and never in the server process: each PDF job runs in a fresh child
    Python process (subprocess; the answer comes back as plain text or bytes, never a pickle) that is killed
    after 10 seconds and also stops itself 2 seconds later should the server die without killing it. At most 2
    PDF jobs run at a time across all clients and at most 1 per client, so one client cannot hold both; anything
    over gets 503 "Busy reading other PDFs, try again shortly." (audited for uploads). The child gets a minimal
    environment (PATH, SYSTEMROOT, TEMP/TMP, PYTHONPATH for the hub package, its time budget): never the session
    secret, LLM keys or any other server setting. On Linux, which is what the container runs, the child's
    address space is capped at 1 GB (RLIMIT_AS). There is no memory cap on Windows: RLIMIT_AS is POSIX-only, so
    a Windows host relies on the 10-second kill and the 50 MB decode cap below. Inside the child, decoded
    stream bytes are capped at 50 MB in all: Flate is inflated in steps that stop one byte past the budget, other
    filters are counted once decoded, and every stream in the file is decoded once at upload (images and
    objects no page uses included), so pdfium never meets a stream that was not counted. Refused with 422 and
    audited: a file that does not start like a PDF, any encrypted PDF (even one that opens without a password),
    more than 50 pages, a page side over 14,400 pt (200 inches), more than 50 MB decoded, fewer than 20
    characters of text (a scan), or more than 10 seconds of reading. The parsed result (cells, pages, boxes) is
    stored with the statement, so confirming, approving and the Source panel never open the PDF again. Page
    images are rendered by pdfium (pypdfium2) in the same kind of child, at most 1600 px wide and 4 megapixels
    in all, once per page: the PNG is kept in the database and repeats are served from there, for the owning
    client only, as `image/png` with `nosniff`. The original-file download sends a sanitised `filename=` plus a
    percent-encoded `filename*=UTF-8''...`, so a name can never add a header line.
15. **Is input validated?** Mapping bodies, webhook URLs, notes and sign-in fields are validated; SQL is
    parametrised everywhere; the UI escapes all file content before display.
16. **Session handling?** Signed cookie (itsdangerous), SameSite=Lax, with the Secure flag on (it can only be
    off with dev sign-in, for plain-http local use). A session ends after 30 minutes without a request, and 8
    hours after sign-in at the most; both times are kept inside the signed cookie, and the sign-out is logged. Outside dev sign-in the server refuses to
    start without `HUB_SESSION_SECRET`. No server-side session store, so a session cannot be revoked before it
    expires except by rotating `HUB_SESSION_SECRET`.
17. **Backups and recovery?** None built in. Copy the SQLite file; there is no tested restore procedure yet.
18. **Logging and monitoring?** Application logs to stdout; no alerting or SIEM feed. Every response has an
    `X-Request-ID` (a well-formed one sent by the caller is kept, otherwise one is made), error bodies carry it
    as `request_id`, and so does every audit entry written during that request, so a support call can be traced
    from the screen to the log. Because a client can choose its own request id, ids are for correlation only,
    not proof of anything: two requests can share one. A Monitoring page shows the straight-through rate, median time from upload to
    loaded, exceptions per administrator and which rules fired.
19. **Data retention and deletion?** Nothing is deleted automatically and there is no per-client delete yet.
20. **Dependencies?** FastAPI, uvicorn, httpx, openpyxl, python-multipart, itsdangerous and (from WO-9)
    pdfplumber 0.11.11 (MIT; brings pdfminer.six (MIT), pypdfium2 (Apache-2.0/BSD-3) and Pillow), pinned in
    `requirements.txt`. reportlab builds sample and test PDFs and is a dev dependency only. PyMuPDF (AGPL) is
    not used. CI runs `pip-audit` (pinned) on `requirements.txt` and fails on any known vulnerability. One
    advisory is ignored by ID: GHSA-rr9w-vmjp-9cg9 (CVE-2026-137940, Pillow ImageMath integer divide/modulo
    overflow, no fixed release yet). It is not reachable here: the hub never calls ImageMath, and Pillow only
    encodes the PNGs pdfium renders; it never opens an uploaded image.
