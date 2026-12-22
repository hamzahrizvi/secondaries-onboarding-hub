# Work order WO-8: drill to source cell

From: Product owner. Approved by: CEO, 22 Dec 2026. Branch `dev/wo-8` from `main`. Dev never merges.
A hidden acceptance suite is written from this contract.

## Why

An analyst or auditor looking at a NAV in the portfolio, an exception, or the reference NAV behind a bid has
to be able to answer "where exactly did this number come from?" without opening the file and hunting. Every
loaded figure must point at the cell it was read from in the original file, show what the cell said, and the
original file must be downloadable. (The closest public project, handshake, does this; see
docs/github_comparison.md item 1.)

## Terms

- **Source row**: the row number a person sees when the file is opened in Excel: 1-based, the header row and
  any blank rows above it counted. For CSV it is the record number (a quoted cell with a line break is still
  one row). For a header in row 1, the first data row is 2.
- **Column**: the Excel letter of the cell's position in the original file (A, B, ... Z, AA ...), counted over
  all columns, including blank-header ones. **Cell**: column + source row, e.g. `D7`.
- **Raw**: the cell as read, as text (`ingest.text`), before any parsing. **Value**: the canonical value stored
  on the position for that field (what the API already returns).
- **Sheet**: the worksheet name for .xlsx (the first sheet, as today), null for CSV.

## Contract

Rows processed from this version on record their source. A statement also keeps the mapping it was processed
with (`mapping`, `date_format`, `decimal`), so a later change to the administrator's saved mapping never
changes where an old figure points.

- `GET /api/positions` items and `GET /api/exceptions` items gain `source_row` (int; null for rows loaded
  before this version). Exceptions keep `row_number` unchanged.
- `GET /api/positions/{id}/source` -> 200
  `{"position_id", "statement_id", "filename", "administrator", "sheet", "source_row",
    "fields": {<field>: {"cell", "column", "header", "raw", "value"}},
    "context": {"columns": [{"column", "header"}], "rows": [{"source_row", "cells": [raw or null, ...]}]}}`
  - `fields` has one entry per canonical field that was mapped for that statement (unmapped fields absent;
    `value` null when the cell was blank).
  - `context.columns` lists every header column of the file in file order; `context.rows` is the source row
    with up to 2 data rows before and 2 after (blank rows skipped, the header row never included), cells in the
    same order as `columns`.
  - 404 for another tenant's position, an unknown id, or a position loaded before this version
    (`{"detail": "Source not recorded for rows loaded before this version."}` for the last case).
- `GET /api/exceptions/{id}/source` -> the same shape with `exception_id` instead of `position_id`, plus
  `"problems"` (the exception's problems as today). `fields[f].value` is null for a field that failed to parse.
- `GET /api/statements/{id}/file` -> the original bytes, byte-identical to the upload, with
  `Content-Disposition: attachment; filename="<original name, sanitised>"`, `Content-Type:
  application/octet-stream`, `X-Content-Type-Options: nosniff`. Any signed-in role of the tenant; 404 across
  tenants. Audited as `file_downloaded` (statement_id, filename). A discarded statement's file is still served.
- `GET /api/rollforward` gains `reference_position_id` (the position the reference NAV came from, or null).
- All existing responses and statuses stay as they are; only keys are added.

## UI

A "Source" panel (side sheet over the page, closes with Esc or the close button, keyboard reachable):
file name, administrator, sheet, row; a small grid of `context` with the source row highlighted, mapped
cells outlined and labelled with their field (failed cells red for an exception); a list "Field / Cell /
File says / Loaded as"; a "Download original" button. Open it from: a Portfolio row (and a hover on each
figure: "From D7, Ending NAV"); an Exceptions row; the "NAV at reference" line on Pricing. Rows loaded before
this version show "Source not recorded" with the download button only. Raw cells are escaped. Same look; fits
646 x 742, 1536 x 864 and 390 x 844 with no page scroll (the grid scrolls sideways inside the panel); new
screenshots in `docs/screens`; a step in `scripts/record_demo.py`.

## Tests

Dev's: CSV and .xlsx source rows and columns (including leading blank rows, a blank-header column, a quoted
cell with a line break, a decimal-comma file, a column past Z); raw vs value; fields only for mapped targets;
context window at the top and bottom of the file; exceptions source with problems; the mapping kept on the
statement after the administrator's mapping changes; old-style rows -> 404 message; download bytes and headers
and audit; tenant isolation for all three endpoints; viewer role allowed; rollforward reference_position_id.

Hand-back: commit hash, exact test counts.

## Clarifications (22 Dec 2026)

1. `context.columns` includes every column up to the last header column, blank-header ones too, with header
   `""`, so the grid lines up with Excel letters; their cells appear in `context.rows`.
2. `fields[f].value` is null when the mapped cell is blank, even if the position stores 0.00 or similar for it.
