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
6. **What roles exist?** admin, analyst, read_only. read_only can only read; only admin manages webhooks.
7. **Is data encrypted at rest?** No. SQLite is a plain file. Disk encryption of the host is the only cover today.
8. **Is data encrypted in transit?** Only if it is deployed behind TLS; the app itself serves plain HTTP.
   Set `HUB_HTTPS_ONLY=1` so the session cookie is only sent over https.
9. **What data is stored?** Uploaded statement files (kept in full), parsed positions, exceptions with raw
   cells, mappings, webhook URLs and secrets, and the audit log. Fund and LP names and amounts; no personal
   data beyond user names from the IdP.
10. **Is client data sent to an AI model?** Only if an LLM key is configured, and then only the column headers
    and up to three sample rows of a file with an unknown layout. With no key, nothing leaves the app. The
    model's answer is only a suggestion; a person confirms the mapping and the checks are plain code.
11. **Are the validation rules AI-driven?** No. All seven rules are coded with `Decimal` arithmetic.
12. **Is there an audit trail?** Yes: sign-ins and sign-outs, uploads (including rejected ones with the reason),
    duplicate files, mapping suggestions and confirmations, processing, resolutions and webhook events, with
    the user. Each entry's hash covers its id, its content and the previous entry's hash, and ids must run
    without gaps, so an edited entry or a deleted one (including the newest, even after later writes) is
    detected by `GET /api/audit/verify`. Clients see only their own entries; only an admin sees the size of
    the global chain. It is tamper-evident, not tamper-proof: someone with write access to the database could
    rewrite the whole chain, and the latest hash is not yet published anywhere outside the app.
13. **How are webhooks secured?** Each webhook gets its own random secret, shown once; every POST carries an
    HMAC-SHA256 of the body in `X-Hub-Signature-256`. The secret is stored in plain text in the database (it has
    to be, to sign). Only http/https URLs to public addresses are accepted: a host that resolves to a loopback,
    private, link-local or reserved address is refused when the webhook is created and again before each send,
    and redirects are not followed. A host could still change its DNS between the check and the connection
    (DNS rebinding); that is not closed yet. At most 5 webhooks per client. Sends run after the response, with
    a 5 second total deadline each. Logs and the audit trail record only the scheme and host, never the path or
    query. **Known gap: no replay protection.** The signed body has no timestamp or nonce, so a captured
    delivery can be replayed to the receiver; receivers should de-duplicate on `statement_id`.
14. **How are uploads handled?** .csv and .xlsx only, 5 MB cap, read with the stdlib csv module and openpyxl in
    read-only mode (no macros run). A spreadsheet's own size declaration is ignored; at most 200 columns and
    50,000 rows are read, and anything over that, an unreadable file or an oversized CSV field is refused with
    422. Every refused upload (413, 415, 422) is written to the audit log. The 5 MB check happens after the
    upload is received, so a request size limit at the proxy is still needed.
15. **Is input validated?** Mapping bodies, webhook URLs, notes and sign-in fields are validated; SQL is
    parametrised everywhere; the UI escapes all file content before display.
16. **Session handling?** Signed cookie (itsdangerous), SameSite=Lax, 8 hour lifetime, with the Secure flag on
    (it can only be off with dev sign-in, for plain-http local use). Outside dev sign-in the server refuses to
    start without `HUB_SESSION_SECRET`. No server-side session store, so a session cannot be revoked before it
    expires except by rotating `HUB_SESSION_SECRET`.
17. **Backups and recovery?** None built in. Copy the SQLite file; there is no tested restore procedure yet.
18. **Logging and monitoring?** Application logs to stdout; no alerting or SIEM feed.
19. **Data retention and deletion?** Nothing is deleted automatically and there is no per-client delete yet.
20. **Dependencies?** FastAPI, uvicorn, httpx, openpyxl, python-multipart, itsdangerous, pinned in
    `requirements.txt`. No automated vulnerability scanning in CI yet.
