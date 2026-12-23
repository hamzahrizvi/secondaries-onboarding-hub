# Work order WO-9: PDF statements

From: Product owner. Approved by: CEO, 22 Dec 2026. Branch `dev/wo-9` from `main` **after WO-8 is merged**
(it builds on WO-8's source references). Dev never merges. A hidden acceptance suite is written from this
contract.

## Why

Most administrators send capital account statements as PDFs, not spreadsheets. Today the hub refuses them.
The closest public projects read PDFs (handshake at known labels, Velocity with an LLM and no review). The hub
should read text-layer PDFs into the same flow as CSV/Excel: suggested mapping, a person confirming, saved per
administrator, the same checks, drift alert and drill-to-source. No OCR: scanned PDFs are refused plainly.

## How a PDF becomes a table (the one new idea)

A PDF is turned into headers and rows, then everything downstream is unchanged.

1. **Table PDFs** (one row per fund and investor, like the CSV): if a page has a table whose first row has at
   least 4 non-empty cells, the first such table's first row is the header and its rows are data. Tables on
   later pages with the same header (as `ingest.norm` compares) are appended; a repeated header row inside a
   table is dropped.
2. **Statement PDFs** (one investor per document, label and value lines such as "Ending Capital Balance
   14,625,000.00", "Fund: Harrowgate Secondaries Fund V", "As of 30 June 2026"): when no table qualifies, each
   text line that ends in a value is a label/value pair. A value is a money amount (digits with `,` `.` `'` or
   spaces, optional brackets, minus or currency sign/code), a date, or, for a line containing a colon, the text
   after the first colon. The label is the text before the value (colon and trailing dots/leaders removed).
   Labels become headers, values become one data row. If a label repeats, the first one wins and later ones get
   " (2)", " (3)". A PDF with several investors' statements (a page break and the same first label again) gives
   one row per statement.
3. Fewer than 2 headers or no data row -> 422 "No table or label/value lines found in the PDF."

`read_table` returns the same `(headers, rows)` for PDFs. Mapping suggestions, saved mappings (by the label
set), drift, rules and exceptions work as for CSV.

## Limits and refusals (all 422, audited as `upload_rejected`, the file not stored)

- Over 5 MB: unchanged from WO-1 (413). Over 50 pages: "The PDF has more than 50 pages."
- Encrypted or password-protected: "The PDF is password-protected."
- No text layer (fewer than 20 extracted characters across all pages): "The PDF has no text layer (scanned?).
  Send a text PDF, CSV or Excel."
- Not a PDF though named .pdf, or unreadable: "Could not read the .pdf file."
- Parsing runs outside the DB lock with a 10 s wall-clock limit -> "The PDF took too long to read."
- Accepted extensions become `.csv`, `.xlsx`, `.pdf` (case-insensitive); the upload control says so.

## Source references (extends WO-8)

For a PDF, `sheet` is "Page N" of the source row's value cell, and each `fields[f]` gains `page` (1-based) and
`bbox` ([x0, top, x1, bottom] in PDF points, rounded to 1 decimal) of the value; `cell` is
`"p<page>:<line>"` for statement PDFs (line = 1-based text line on that page) and `"p<page>:r<row>c<col>"` for
table PDFs; `column` is null for statement PDFs. `source_row` is the 1-based data row (statement number for
statement PDFs). `context` for statement PDFs: `columns` are the labels, `rows` the one row. The Source panel
shows "Page 2, line 14" and, instead of the grid, the page rendered as an image with the value's box
highlighted: `GET /api/statements/{id}/pages/{n}.png` (tenant-scoped, 404 otherwise, at most 1600 px wide,
`image/png`, nosniff). Download original works as in WO-8.

## Clarifications

- Table-PDF cell `p<page>:r<row>c<col>`: rows are counted on that page with the table's header row as r1 (first
  data row is r2); columns 1-based. `column` for a table PDF is the Excel-style letter of that column (A, B, ...).
- Statement-PDF `context.columns` items are objects `{"column": null, "header": <label>}`, as in WO-8.

## Library

`pdfplumber` (MIT) in requirements.txt, pinned. `reportlab` in requirements-dev.txt only, for building sample
and test PDFs. Do not add PyMuPDF (AGPL). Note the new dependency in the security questionnaire.

## Samples, UI, tests

- Samples (invented names): `samples/harrowgate_partners_2026Q2_statement.pdf` (two investors' statement
  pages, label/value) and `samples/larchwick_fund_services_2026Q4.pdf` (the Q4 CSV as a 2-page table PDF with
  the header repeated on page 2). Their figures must pass the rules except one deliberate R1 break.
- UI: the upload accepts .pdf; mapping shows labels as the source column with the value as the sample; the
  Source panel as above. Same look and sizes; screenshots; a PDF step in `scripts/record_demo.py`.
- Dev's tests: table PDF across pages with a repeated header; statement PDF with colon, leader dots, brackets,
  currency codes, a date line, repeated labels, two statements; decimal-comma statement; each refusal
  (encrypted, scanned/no text, over 50 pages, not a PDF, timeout with a stubbed slow parser); saved mapping
  reused on the next quarter's PDF; drift when a label changes; source page/bbox/cell for both kinds; page PNG
  endpoint size, type and tenant isolation; a prompt-injection line in a PDF changes nothing with the heuristic.

Hand-back: commit hash, exact test counts.

## Also (Security notes from the WO-8 review)

- `source_view` / `exception_source`: if the stored row cannot be found on re-parse, return 404 "Source row not
  found in the stored file." instead of a 500 (`next(..., None)`).
- `GET /api/statements/{id}/file`: add `filename*=UTF-8''<percent-encoded original name>` alongside the
  sanitised `filename=` so non-ASCII names survive; header injection must stay impossible.
