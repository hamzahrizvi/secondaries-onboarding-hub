# Work order WO-7: column-drift alert

From: Product owner. Approved by: CEO, 22 Dec 2026. Branch `dev/wo-7` from `main`. Dev never merges.
A hidden acceptance suite is written from this contract.

## Why

The hub's promise is "map an administrator once, then its files load on their own". Administrators change
their layouts without telling anyone: a column renamed, one added, one dropped. Today a file whose saved
columns are all present loads even when it has new columns, so a newly added column (say recallable
distributions) is silently ignored; and a file missing a saved column falls back to a fresh suggestion with
no explanation. Drift must stop auto-load, say exactly what changed, carry the old mapping over, and let a
person confirm.

## Contract change (replaces WO-1's "all saved source columns present" rule)

Header comparison ignores case and extra spaces (`ingest.norm`). A saved mapping stores every source header
it was confirmed with, including the ones mapped to null ("not used").

- File headers equal to the saved headers (as a set, order ignored, case and spaces ignored) -> loads straight
  away as today. The saved mapping is applied by normalised header name.
- Otherwise -> **drift**. 201 `{"id", "status": "needs_mapping", "headers", "sample_rows", "suggestion",
  "drift": {"administrator", "added": [header], "removed": [header], "renamed": [{"from", "to", "target"}]}}`.
  - `added`: in the file, not in the saved headers. `removed`: saved, not in the file.
  - `renamed`: a removed header paired with an added header when the added one would be suggested (heuristic,
    or the LLM when on) for the same target the removed one had, or, failing that, their normalised names are
    at least 0.8 similar (`difflib.SequenceMatcher`). Each header is in at most one pair; a paired header is
    listed only under `renamed`, not under `added`/`removed`. Only headers mapped to a target can be renamed.
  - `suggestion.mapping`: kept headers keep their saved target; a renamed header gets its old target; other
    added headers get the suggester's guess; date format and decimal come from the saved mapping;
    `suggested_by` is `"saved"` when nothing was guessed, else as today.
- `GET /api/statements/{id}` returns the same `drift` object while the statement waits (null otherwise).
- Drift is audited (`column_drift`, with the three lists) and each of the tenant's webhooks gets
  `{"event": "statement.drift", "statement_id", "tenant", "administrator", "added", "removed", "renamed"}`,
  signed as usual (same delivery rules, pause and caps).
- Confirming a drifted file saves the new mapping (with its full header list) and processes it, as today.
  With two-person approval on it waits for a second person, as any changed mapping does.
- Mappings saved before this change have no stored header list: treat their mapping keys as the header list.
- `GET /api/monitoring` adds `drift_by_administrator: [{"administrator", "count", "last_at"}]`.

## UI

Mapping page, when the waiting file drifted: a banner under the page head, "Columns changed since the last
file from <administrator>", with small chips "+N added", "-N removed", "N renamed" (hover lists them). In the
table, added rows carry a "new" tag and renamed rows "was <old name>"; removed columns are listed under the
table, dimmed. The Upload result for a drifted file says "Columns changed: check the mapping" in amber and
opens Mapping. The Mapping badge counts it. Monitoring shows drift per administrator as plain rows. Same look,
fits 646 x 742 / 1536 x 864 / 390 x 844 with no page scroll; screenshots of the drift state in `docs/screens`.

## Tests and samples

Dev's tests: identical headers load; case/space-only change loads; added column; removed column; renamed by
suggestion; renamed by similarity; removed + added that don't pair; unused (null) column removed counts as
drift; webhook event; audit; old-style saved mapping; two-person on. Add one drifted sample file for an
existing sample administrator (e.g. Larchwick Q4 with a renamed and an added column) and a step in
`scripts/record_demo.py` that shows the banner, confirms, and moves on.

Hand-back: commit hash, exact test counts.

## Add-ons (CEO approved, 22 Dec 2026)

1. `suggested_by` is `"saved"` only when no header needed the suggester (for example only removed columns). If
   any added header was run through the suggester, even if it came back null or was paired as a rename, it is
   `"heuristic"` or `"llm"`.
2. The audit log is append-only in the database: SQLite triggers RAISE on UPDATE and DELETE of the audit
   table. Tamper tests that edit the database directly drop the triggers first (a tamperer needs schema
   access). Test: an UPDATE and a DELETE through the app's connection both fail.
3. Prompt-injection test: a header or sample cell carrying an instruction for the model, run through
   `llm_suggest` with a fake model that obeys it; the result is still validated (no target twice, schema
   targets only) and nothing loads from it; with the heuristic the mapping is unchanged. Only the headers and
   up to 3 sample rows are sent to the model.
4. Repo hygiene: `LICENSE` (MIT), `SECURITY.md`, `CONTRIBUTING.md`, a License line in the README.
