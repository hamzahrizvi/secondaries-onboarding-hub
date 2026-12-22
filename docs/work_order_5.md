# Work order WO-5: Security's final findings

From: Product owner. Approved by: CEO, 22 Dec 2026. Branch `dev/wo-1`. Dev never merges.
From Security's merge check of 78ea38c. Each fix gets a regression test that fails on the old code.

## Block merge

1. **xlsx parse time and the second parse under the lock.** A 105 KB xlsx unzipping to just under 50 MB
   took 13.6 s to read, and `process()` reads the file again inside the lock (upload with a saved mapping,
   confirm, approve), so another tenant's GET waited 7.6 s.
   - Lower the declared-uncompressed cap for xlsx to 5 MB (a capital account statement is a few hundred
     rows; say the limit in the 413 message and the questionnaire).
   - Never parse inside the lock: parse once outside it and pass the rows into `process()`; for confirm and
     approve, parse outside the lock before taking it.
   - Regression test: a file near the new cap parses in under 1 s, and another tenant's GET answers in
     under 0.5 s while it loads.

## Fix now

2. **Two-person approval skipped by renaming the administrator.** Product owner changes WO-3's rule:
   while `two_person_mapping` is on, every mapping confirm (including the first for a new administrator)
   goes to approval, except a confirm that is identical to the saved mapping for that administrator.
3. **Approver identity.** Compare accounts, not display names: store a stable account id in the session
   (OIDC `sub` with the issuer; for dev login the name casefolded and trimmed) and keep `pending_by_id`;
   the approver's id must differ. The audit shows both names and both ids.
4. **Pause stops loading, not only uploads.** While intake is paused, confirm and approve return 423 too.
5. **Held webhooks.** A held event goes only to hooks that existed when it happened. A held event is never
   dropped for the in-flight cap: it stays held until there is room.
6. **API docs.** `/docs`, `/redoc` and `/openapi.json` exist only when dev login is on (production has none,
   so its CSP has no exception). Update the README and record_demo accordingly.
7. **Docs.** The questionnaire says plainly: an admin can switch two-person approval off (audited);
   clients can choose their own request id, so ids are for correlation, not proof; and the 5 MB limit.

Hand-back: commit hash, exact test counts.
