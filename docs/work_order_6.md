# Work order WO-6: Tester's findings

From: Product owner. Approved by: CEO, 22 Dec 2026. Branch `dev/wo-1`. Dev never merges.
From the Tester's eight-persona run in Edge on 395a0d9. Fix in both layers where it says so, with a test each
(API tests, plus the Edge test file for UI behaviour).

## Broken
1. **Double submit.** One shared helper in app.js: every write button is disabled (with a spinner) while its
   request is in flight, and Enter-to-submit goes through the same helper. Server side too:
   `POST /api/bids` with the same interest, reference date, closing date, bidder and pct as an existing bid
   -> 409; `POST /api/webhooks` with a URL the tenant already has -> 409. Resolve and notice already answer
   409 on a repeat: with the helper the second request is never sent.
2. **Header-only file.** An upload with headers but no data rows -> 422 "The file has no data rows." (audited
   `upload_rejected`). No mapping is ever saved from an empty file.
3. **Stale roll-forward.** On a roll-forward or bid error, clear the waterfall and figures and show the error
   in place, not only as a toast.
4. **Discard a mistaken upload.** `POST /api/statements/{id}/discard` (admin, analyst; only while
   `needs_mapping` or `awaiting_approval`; else 409) -> status `discarded`, audited; it leaves the Mapping
   badge. A Discard button on Mapping (hold to confirm). Re-uploading a file that is still waiting says
   "Already uploaded and waiting for mapping" and opens Mapping on it.

## Confusing
5. **Plain error text.** Turn validation errors into plain sentences ("Add a note.", "Notes are up to 2,000
   characters.", "The closing date is before the reference date."); keep `request_id`. Note fields get
   `maxlength=2000`.
6. **Restated files.** When every row of a processed file is an R5 duplicate, the result is an amber notice,
   not green: "Every row is already loaded from file N. Restatements are not supported yet."
7. **All notices visible.** The Pricing flows list also shows notices outside the window, dimmed, with why
   ("after closing", "covered by the 31 Dec statement").
8. **Bid sanity.** A bid above 100% shows a "premium" chip; above 120% the bid box warns before saving (an
   in-app notice, no confirm popup). The best-bid tick stays, but premium bids carry the chip in the list.
9. **Webhooks over https only** when dev login is off (dev login may keep http for local receivers).
10. **Interest picker** shows fund and LP on two lines at every width so LPs can be told apart.
11. **Read-only** users see Upload's inputs disabled too, not only the button.
12. Enter in a note field submits it (through the helper in item 1).

## Ugly
13. Toasts at the bottom centre, 3 s, never over the page head or its controls; at most two visible.
14. Mapping at 646: the decimal-mark dropdown sits on the same row as the date format.
15. One date format on Pricing (the same native date input for reference and closing; ISO text elsewhere).
16. Plurals: "1 exception", "1 position".
17. Phone Exceptions: fund, LP and "file N, row N" on their own lines; the note box below them.
18. Monitoring at 1536: cards size to their content.

Re-take `docs/screens` for every page touched and look at them. Run the Edge tests only when the product owner
says the profile is free (it is free now). Hand-back: commit hash, exact test counts.
