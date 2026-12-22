# Work order WO-3: close the last blockers, match the finance apps' look and safeguards

From: Product owner. To: Dev. Approved by: CEO, 22 Dec 2026. Branch `dev/wo-1`. Dev never merges.
The WO-1 contract shapes stay (the hidden gate runs against them). New behaviour is additive and, where it
could change a contract response, off by default per tenant.

Decision on "one finance hub": the three apps stay separate codebases (different users, stacks, and repo
visibility: the Plaid app is public, the payments desk private). This app matches their look and their
safeguards instead.

## A. Security blockers left from the re-check (must close)

1. **xlsx CPU bomb.** Before openpyxl, sum the declared uncompressed sizes of the zip members
   (`zipfile.ZipFile(io.BytesIO(data)).infolist()`); over 50 MB -> 413 (audited `upload_rejected`). Also a bad
   zip -> 422. Regression test with a ~50 KB xlsx that declares > 50 MB.
2. **Webhook delivery must never use request threads.** `deliver` only submits to the webhook pool and
   returns. The pool worker sends, then writes the audit entry under the lock. Per-tenant cap of 5 sends in
   flight; over the cap -> audit `webhook_skipped`. A real wall-clock deadline of 5 s per send (stream the
   response and abort once 5 s have passed; `fut.cancel()` where a send never started). A slow tenant must
   not delay another tenant's hook or any API call. Regression test: one tenant with 5 slow receivers and
   20 uploads; another tenant's GET answers in under 0.5 s and its own hook is sent.
3. **LLM call off the lock** (it is a network call like the webhook and IdP calls).

## B. Safeguards from the other finance apps

From the Agent Payments Desk and the Rizvi Finance Plaid app, adapted to this domain:
1. **Request ids.** Every response carries `X-Request-ID` (accept a well-formed incoming one, else generate).
   It goes into every audit entry written during that request and into error bodies (`{"detail", "request_id"}`).
2. **Security headers** on every response: `Content-Security-Policy` with no `unsafe-inline` for scripts
   (move the page's JS and CSS to `/static/app.js` and `/static/app.css`; fonts self-hosted or system),
   `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
   `Permissions-Policy` with camera, microphone and geolocation off. `/docs` may need its own relaxed CSP:
   keep it working.
3. **Idle sign-out** after 30 minutes without a request (on top of the 8 h maximum). Audited.
4. **Pause intake** (admin, per tenant): while on, uploads get 423 with a plain message and webhooks are held
   (sent when intake resumes). Audited on and off.
5. **Two people for mapping changes** (admin setting per tenant, default off): when on, confirming a mapping
   that differs from the administrator's saved one leaves the statement `awaiting_approval`; a different user
   (admin or analyst) approves or rejects it, and only then is the file processed. A first mapping for a new
   administrator still needs one person. Audited with both names.
6. **Audit export** (admin): `GET /api/audit/export` -> a zip with `audit.jsonl` (own tenant), `verify.json`
   and `manifest.txt` (sha256 of each file). Audited.
7. Endpoints for 4 and 5: `GET/PUT /api/settings` `{"intake_paused": bool, "two_person_mapping": bool}`
   (admin to change, any role to read), `POST /api/statements/{id}/approve` and `/reject` `{"note"}`.

## C. Look and feel: match the payments desk (and Rizvi Finance)

Read these before writing UI, and port the look to plain HTML/CSS/JS (no build step):
`C:\Users\hrizvi\Downloads\Git\agent-payments-desk\web\app\globals.css`, `shell.tsx`, `ui.tsx`,
`dots.tsx`, `icons.tsx`, `about.tsx`, and the standing UI verdicts in
`C:\Users\hrizvi\.claude\projects\C--Users-hrizvi-Downloads-CV\memory\app-ui-verdicts.md` (acceptance checks).
Read only; change nothing in that repo.

- Navy to indigo gradient (`#00172e` -> `#0b2a5c` -> `#2b2b82`), the faint 6-column lines, the rolling dot
  field canvas (respect `prefers-reduced-motion`), frosted glass cards, Inter or system sans, aqua accent,
  small mono labels, the same type scale, one card style.
- Sidebar grouped: Work (Upload, Mapping, Exceptions, Approvals when two-person is on), View (Portfolio,
  Monitoring), Advanced (Audit, Webhooks, Settings). Profile (name, client, role, sign out) at the bottom.
  Under 600 px: floating bottom bar like the desk. Back/forward and `#tab` links keep working.
- Top bar: right-side controls only, 40 px: Ctrl K quick actions palette, refresh, About (i) with a short
  tour of the flow. Page head = title, one dim summary line, at most one small glass button that names its
  outcome and folds to its icon under 760 px. Never the page name twice, never two white primary buttons.
- Thin outline icons (stroke 1.5) everywhere, about 1.2x the text size; status as small coloured outline
  icons with the word on hover; rule codes as pills with the reason on hover.
- "Confirm and load" is a hold-to-confirm button (about 1 s, Space held works too). Switches are 32 x 18 and
  flip on click without waiting for the server. Toasts and in-app sheets, never alert/confirm; sheets use
  the same dark glass. Entrance animation, skeleton shimmer while loading, tab pill glide; buttons stay still
  under the cursor (no magnetic effect).
- Portfolio: animated readouts (count-up) of total commitment, NAV and unfunded per currency above the table.
- Monitoring (new, read from the audit log and tables): straight-through rate (files loaded with no mapping
  step), exceptions per administrator, rules that fired as plain rows (no bars), median processing time.
- Webhooks page (admin): add, list, delete, last delivery result per hook.
- No "demo", "sandbox" or "prototype" text. Every screen fits 646 x 742 with no page scroll (lists scroll
  inside their card), and also 1536 x 864 and a 390 x 844 phone. Measure with innerWidth/innerHeight.
- Check it in a real browser: Playwright with `channel="msedge"` and the ONE fixed profile folder
  `C:/Users/hrizvi/AppData/Local/Temp/cv-edge-profile`, one Edge at a time, closed when done. Save
  screenshots of every page at the three sizes to `docs/screens/` and look at them.

## C2. Mapping

- Load `.env` from the repo root at startup if present (stdlib parse; never override a variable already set;
  never log values). A real `.env` with `LLM_*` now exists there (gitignored); don't print or commit it.
- Product owner's test-lab run on 22 Dec with deepseek-chat on 6 files (3 samples, 3 unseen): the LLM
  mapped every column on all 6, about 1 s each; the heuristic missed one standard capital-account term on
  the unseen administrator. Add the standard ILPA capital-account vocabulary to the heuristic's synonyms
  (beginning/ending capital balance or account balance, paid-in capital, remaining/unfunded commitment,
  QTD/period columns, recallable), not names from any one file.
- The Mapping page shows who suggested it (model or built-in) as a small state icon with the word on hover.

## D. Docs

Update `security_questionnaire.md` (request ids, headers, idle sign-out, pause, two-person, export),
`README.md` and `architecture.md`. Keep claims exact.

Hand-back: commit hash, exact test counts, the screenshot folder, anything not done.
