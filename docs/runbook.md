# Runbook

## A statement failed validation

1. Open **Exceptions**. Each row shows file number / row number, the fund and LP, and the rule codes.
   Hover a code for the reason, e.g. "Roll-forward is off by 25000.00 ...".
2. Work out which side is wrong:
   - **R0 parse**: a blank or unreadable value. Check the raw cell (hover the fund name). If a whole column
     fails, the mapping is probably wrong (wrong column, wrong date format or decimal mark), see below.
   - **R1 roll-forward**, **R2 unfunded**: the administrator's numbers do not add up. Ask the administrator
     for a corrected statement; do not edit figures in the hub.
   - **R3 quarter end**: an off-cycle statement or a typo in the date. Confirm with the administrator.
   - **R4 currency**: a currency outside the accepted list or a typo.
   - **R5 duplicate**: the same fund, LP and date already loaded (earlier in the file or from another file).
     Usually a resend; resolve with a note saying which statement holds the row.
   - **R6 negative**: commitment, contributions, distributions or NAV below zero; almost always a sign error.
3. If the administrator sends a corrected file, upload it. Rows already loaded come back as R5 (they are not
   double counted); the corrected rows load.
4. Resolve the exception with a note that says what you checked and with whom ("Larchwick confirmed NAV,
   corrected file 14 loaded"). The note and your name go to the audit log. Resolving does not load the row.
5. Check **Audit**: the chain badge should read "chain ok". If it says "broken at N", stop and escalate: an
   entry was edited or removed outside the app.

## A client's administrator changed its columns

What happens: on upload the hub compares the file's headers with the ones the saved mapping was confirmed
with (case and spacing aside). Any added, removed or renamed column stops the file: it shows as **needs
mapping** with a "Columns changed" banner, an amber result on Upload, a `column_drift` audit entry and a
`statement.drift` webhook post. The saved mapping is carried over: kept columns keep their field, a renamed
column keeps its old field, a new column gets a suggestion.

1. Open **Mapping**, pick the file. Hover the banner's chips for the column names. Check the rows tagged
   "new" and "was ..." first, then the date format and the decimal mark against the sample values. Removed
   columns are listed dimmed under the table; if one held a required field, map the column that replaced it.
2. Confirm. The new mapping replaces the old one for this administrator and the file is processed.
3. Look at **Exceptions** for that file. A burst of R0 on one field means a wrong date format or decimal mark;
   a burst of R1 or R2 often means two money columns are swapped.
4. A file uploaded by mistake can be discarded while it waits for mapping or approval (hold **Discard** on
   Mapping); it leaves the queue, the discard is audited and the same file can be uploaded again later.
   A processed file cannot be mapped again (the API answers 409) and there is no "unload" in this version.
   If a wrong mapping loaded rows that passed every check, escalate to an admin before anyone uses the
   positions: the fix today is a manual database change, which the audit log will not cover.
5. If the administrator renamed itself, upload under the new name; it starts with no saved mapping.

## Pausing intake for a client

Settings, **Pause intake** (admin). From then on uploads, mapping confirms and approvals answer 423 and nothing
new loads. The pause applies to requests that start after it: an upload whose file is already being read
finishes and loads, and its webhook posts are held. Resuming sends the held posts, only to webhooks that
existed when the file loaded, a few at a time; none is dropped.
