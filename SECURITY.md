# Security

## Reporting a problem

Please do not open a public issue. Open a private security advisory on this repository instead
(Security tab, "Report a vulnerability"). Say what you found, how to reproduce it and what it lets someone do.
You will get a reply on the advisory.

## In scope

- The hub's code in this repository: `hub/` (API, sign-in, sessions, roles, tenant separation, file parsing,
  the mapping suggester, webhooks, the audit log) and `hub/static/` (the UI).
- The Dockerfile and the default settings it ships with.

Out of scope: a deployment you run yourself (your proxy, TLS, host and identity provider), denial of service
by volume, and anything that needs `HUB_DEV_LOGIN=1`, which is for local use only and must never be set in
production.

## Known limits

These are documented rather than hidden; reports that only restate them are not needed:

- Data is not encrypted at rest (SQLite file); webhook secrets are stored in plain text.
- The audit log is tamper-evident, not tamper-proof: someone who can change the database schema can drop the
  append-only triggers and rewrite the chain.
- No SOC 2 or ISO 27001 audit has been done.

The full list, with the reasoning, is in `docs/security_questionnaire.md`.
