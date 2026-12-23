"""Read a statement file, suggest a column mapping, parse values and check each row against the rules."""
from __future__ import annotations

import csv
import difflib
import io
import json
import math
import re
import zlib
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


REQUIRED = ["fund_name", "lp_name", "as_of_date", "currency", "commitment", "contributions", "distributions", "nav",
            "unfunded", "opening_nav", "period_contributions", "period_distributions", "period_gains"]
FIELDS = REQUIRED + ["recallable_distributions"]
MONEY = FIELDS[4:]
CURRENCIES = {"USD", "EUR", "GBP", "CHF", "JPY", "CAD", "AUD", "SEK", "NOK", "DKK", "SGD", "HKD"}
QUARTER_ENDS = {(3, 31), (6, 30), (9, 30), (12, 31)}
TOLERANCE = Decimal("1.00")
MAX_ROWS, MAX_COLS, MAX_HEADER = 50_000, 200, 200  # MAX_HEADER: characters in a column name


class TooBig(ValueError):
    pass

DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d-%m-%Y", "%Y/%m/%d",
                "%d %B %Y", "%B %d, %Y", "%b %d, %Y", "%Y%m%d", "%d.%m.%y", "%d/%m/%y"]

# Normalised header (lowercase, umlauts spelled out, letters and digits only) -> target field.
SYNONYMS = {
    "fund_name": "fund fundname fondsname fonds partnership vehicle fundvehicle portfoliofund fundentity investmentname zielfonds",
    "lp_name": "lp lpname investor investorname limitedpartner partner partnername anleger anlegername investorin "
               "kommanditist gesellschafter holder client clientname shareholder",
    "as_of_date": "asofdate asof date statementdate periodend periodenddate reportingdate valuationdate stichtag datum "
                  "berichtsdatum quarterend reportdate navdate bewertungsstichtag periodendedate",
    "currency": "currency ccy curr currencycode waehrung whrg fundcurrency",
    "commitment": "commitment totalcommitment capitalcommitment commitmentamount zeichnungsbetrag kapitalzusage zusage "
                  "committedcapital commitments gesamtzusage",
    "contributions": "contributions contributionsitd itdcapitalcontributions capitalcontributionsitd cumulativecontributedcapital totalpaidincapital cumulativecontributions paidin paidincapital cumulativepaidin cumulativecalled called "
                     "calledcapital totalcontributions einzahlungen einzahlungenkumuliert abrufekumuliert "
                     "kumulierteeinzahlungen drawn drawncapital contributedcapital capitalcalled itdcontributions",
    "distributions": "distributions distributionsitd itdcapitaldistributions capitaldistributionsitd totaldistributionsitd cumulativedistributions totaldistributions cumulativedistributed distributed "
                     "ausschuettungen ausschuettungenkumuliert kumulierteausschuettungen itddistributions",
    "nav": "nav endingcapitalbalance endingaccountbalance closingcapitalbalance closingaccountbalance endingnavnetofincentiveallocation endingpartnerscapital endingbalancenav closingnav endingnav netassetvalue closingcapitalaccount endingcapitalaccount capitalaccount navende "
           "nettoinventarwert closingbalance endingbalance navclose fairvalue endnav",
    "unfunded": "unfunded remainingunfundedcommitment unfundedcommitmentremaining remainingcommitmentunfunded endingunfundedcommitment unfundedcommitment remainingcommitment uncalled uncalledcommitment offenezusage nichtabgerufen "
                "restzusage outstandingcommitment opencommitment unfundedamount",
    "opening_nav": "openingnav beginningcapitalbalance beginningaccountbalance openingcapitalbalance openingaccountbalance beginningnavnetofincentiveallocation beginningpartnerscapital beginningnav startnav openingcapitalaccount beginningcapitalaccount navanfang anfangsnav "
                   "openingbalance beginningbalance priornav startingnav",
    "period_contributions": "periodcontributions capitalcontributionsqtd qtdcapitalcontributions contributionsqtdcashandnoncash contributionscashandnoncash contributionscashnoncash capitalcontributionsperiod contributionsforperiod contributionsperiod contributionsintheperiod calledinperiod periodcalls "
                            "qtdcontributions contributionsqtd einzahlungenperiode periodeneinzahlungen "
                            "capitalcalledinperiod contributionsthisperiod quartercontributions",
    "period_distributions": "perioddistributions capitaldistributionsqtd qtdcapitaldistributions distributionsqtdcashandnoncash distributionscashandnoncash distributionscashnoncash capitaldistributionsperiod distributionsforperiod distributionsperiod distributionsintheperiod distributedinperiod "
                            "qtddistributions distributionsqtd ausschuettungenperiode periodenausschuettungen "
                            "distributionsthisperiod quarterdistributions",
    "period_gains": "periodgains totalnetincomeloss netincomeloss netincreaseinpartnerscapital netchangeincapital qtdnetgainloss totalgainloss gains netgain netgainloss gainloss investmentgainloss unrealisedgain unrealizedgain "
                    "valuechange wertaenderung wertaenderungperiode ergebnis periodenergebnis performance netincome pnl "
                    "profitloss gainslosses changeinvalue periodgainloss",
    "recallable_distributions": "recallabledistributions recallabledistributionsitd recallabledistributionsqtd recallablecapital distributionssubjecttorecall recallable recallabledist recallableamount "
                                "rueckrufbareausschuettungen wiederabrufbar",
}
_LOOKUP = {syn: target for target, words in SYNONYMS.items() for syn in words.split()}


def norm(header: str) -> str:
    h = header.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        h = h.replace(a, b)
    return re.sub(r"[^a-z0-9]", "", h)


def similar(name: str, candidates: list[str], cutoff: float = 0.8) -> str | None:
    """The candidate whose norm() is most like name (ratio >= cutoff), else None. The cheap upper bounds go first,
    so a full ratio is only worked out when it could still win."""
    sm, best, out = difflib.SequenceMatcher(None), cutoff, None
    sm.set_seq2(name)  # the side SequenceMatcher indexes: set once
    for c in candidates:
        sm.set_seq1(norm(c))
        if sm.real_quick_ratio() >= best and sm.quick_ratio() >= best and (r := sm.ratio()) >= best and (r > best or out is None):
            best, out = r, c
    return out


def column_drift(headers: list[str], saved_headers: list[str], saved: dict, guess: dict) -> tuple[dict, dict, bool]:
    """How a file's headers differ from the ones a mapping was saved with (WO-7), compared by norm().
    saved: saved header -> target (unused headers may be absent); guess: the suggester's header -> target for the
    file. Returns ({"added", "removed", "renamed"}, carried-over mapping for the file, whether the suggester was needed:
    true when the file has any new header, even one paired as a rename or left unmapped)."""
    in_file, was = {norm(h) for h in headers}, {norm(h) for h in saved_headers}
    target = {norm(h): t for h, t in saved.items() if t}
    added = [h for h in headers if norm(h) not in was]
    removed = [h for h in saved_headers if norm(h) not in in_file]
    pairs = {}  # removed -> added; first by the suggester's target, then by name similarity
    for by_guess in (True, False):
        for r in removed:
            t, free = target.get(norm(r)), [a for a in added if a not in pairs.values()]
            if not t or r in pairs or not free:
                continue
            if by_guess:
                a = next((a for a in free if guess.get(a) == t), None)
            else:
                a = similar(norm(r), free)
            if a:
                pairs[r] = a
    renamed_to = {a: target[norm(r)] for r, a in pairs.items()}
    mapping = {h: target.get(norm(h)) if norm(h) in was else renamed_to.get(h) for h in headers}
    used = {t for t in mapping.values() if t}
    for h in added:
        if h not in renamed_to and (t := guess.get(h)) and t not in used:
            mapping[h], used = t, used | {t}
    return ({"added": [h for h in added if h not in renamed_to], "removed": [r for r in removed if r not in pairs],
             "renamed": [{"from": r, "to": a, "target": target[norm(r)]} for r, a in pairs.items()]}, mapping, bool(added))


def text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return str(v).strip()


def grid(data: bytes, filename: str) -> dict:
    """The first sheet as read (WO-8). {"sheet": name or None for CSV, "header_row": its source row,
    "columns": [(0-based index, header)] for the columns that have a header, "rows": [(source row, [cells])] for the
    non-blank rows below the header}. A source row is the row number Excel shows: 1-based, blank rows above the
    header counted; for CSV the record number (a quoted cell with a line break is one row). ValueError when unreadable."""
    def capped(rows):
        """Rows cut to MAX_COLS with trailing blanks dropped; ValueError past MAX_ROWS."""
        out = []
        for r in rows:
            r = list(r[:MAX_COLS])
            while r and r[-1] is None:
                r.pop()
            out.append(r)
            if len(out) > MAX_ROWS:
                raise TooBig(f"The file has more than {MAX_ROWS} rows.")
        return out

    if filename.lower().endswith(".pdf"):
        return pdf_grid(data)
    sheet = None
    if filename.lower().endswith(".xlsx"):
        try:
            import openpyxl  # imported here: the PDF child imports this module and never needs it
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            ws = wb.worksheets[0]
            sheet = ws.title
            ws.reset_dimensions()  # never trust the file's <dimension>: A1:XFD2000 would pad every row to 16,384 cells
            raw = capped(ws.iter_rows(max_col=MAX_COLS, values_only=True))
            wb.close()
        except TooBig:
            raise
        except Exception as e:
            raise ValueError(f"Could not read the .xlsx file ({type(e).__name__}).") from None
    else:
        try:
            s = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            s = data.decode("cp1252", errors="replace")
        first = s.split("\n", 1)[0]
        delim = max(",;\t|", key=first.count)
        try:
            raw = capped(csv.reader(io.StringIO(s), delimiter=delim))
        except csv.Error as e:
            raise ValueError(f"Could not read the .csv file ({e}).") from None
    blank = lambda r: all(text(c) == "" for c in r)
    top = next((i for i, r in enumerate(raw) if not blank(r)), None)  # read_only xlsx fills skipped rows, so index = row
    if top is None:
        raise ValueError("The file is empty.")
    cols = [(i, text(h)) for i, h in enumerate(raw[top]) if text(h)]
    check_headers([h for _, h in cols])
    return {"sheet": sheet, "header_row": top + 1, "columns": cols,
            "rows": [(i + 1, r) for i, r in enumerate(raw) if i > top and not blank(r)]}


def check_headers(headers: list[str]) -> None:
    if not headers:
        raise ValueError("The first row has no column headers.")
    if long := next((h for h in headers if len(h) > MAX_HEADER), None):
        raise ValueError(f"Column name too long: {long[:40]}... (over {MAX_HEADER} characters).")
    if len(set(headers)) != len(headers):
        raise ValueError("Two columns have the same header.")


# ---- PDF statements (WO-9) ----

PDF_PAGES, PDF_MIN_CHARS, PDF_MAX_SIDE, PDF_MAX_BYTES = 50, 20, 14400, 50 * 1024 * 1024  # MAX_SIDE: 200 inches in points
EXPANDS = "The PDF expands to more than 50 MB."


class Expands(ValueError):
    pass


_left = [PDF_MAX_BYTES]  # decoded stream bytes still allowed in this process


def _take(n: int) -> None:
    _left[0] -= n
    if _left[0] < 0:
        raise Expands(EXPANDS)


class _CappedInflate:
    def __init__(self, *a):
        self.d = zlib.decompressobj(*a)

    def decompress(self, data: bytes, max_length: int = 0) -> bytes:
        out = self.d.decompress(data, max(_left[0], 0) + 1)  # never more than one byte past the budget
        _take(len(out))
        return out

    def flush(self, *a) -> bytes:
        out = self.d.flush(*a)
        _take(len(out))
        return out

    def __getattr__(self, name):
        return getattr(self.d, name)


class _CappedZlib:
    """Stands in for pdfminer's zlib: inflates within the budget."""
    error = zlib.error
    decompressobj = _CappedInflate

    @staticmethod
    def decompress(data: bytes) -> bytes:
        d = _CappedInflate()
        out = d.decompress(data) + d.flush()
        if not d.eof:
            raise zlib.error("incomplete or truncated stream")  # as zlib.decompress would: pdfminer then tries harder
        return out


def cap_streams(limit: int = PDF_MAX_BYTES) -> None:
    """Cap the bytes pdfminer may decode in this process (call it in the PDF child): Flate output is metered as
    it inflates, other filters' output once decoded."""
    import pdfminer.pdftypes as t
    _left[0] = limit
    t.zlib = _CappedZlib
    if not getattr(t.PDFStream.decode, "capped", False):
        plain = t.PDFStream.decode

        def decode(self):
            flate = any(f in t.LITERALS_FLATE_DECODE for f, _ in self.get_filters())
            plain(self)
            if not flate:  # ponytail: LZW/RunLength output is counted after decoding; RLIMIT_AS bounds the spike on POSIX
                _take(len(self.data))
        decode.capped = True
        t.PDFStream.decode = decode


def _decode_all(doc) -> None:
    """Decode every stream once (images too), so the byte cap covers what pdfium renders later."""
    from pdfminer.pdftypes import PDFStream
    for xref in doc.xrefs:
        for objid in xref.get_objids():
            try:
                obj = doc.getobj(objid)
                if isinstance(obj, PDFStream):
                    obj.get_data()
            except Expands:
                raise
            except Exception:
                continue
_CUR = "|".join(sorted(CURRENCIES)) + "|[$€£¥]"
_NUM = r"\d{1,3}(?:[,.'’ \u00a0]?\d{3})*(?:[.,]\d+)?"
_MONEY_END = re.compile(rf"(?:^|(?<=\s))((?:(?:{_CUR})\s?)?-?\(?-?(?:(?:{_CUR})\s?)?{_NUM}\)?(?:\s?(?:{_CUR}))?)$")
_MON = r"(?:jan|feb|m[aä]r|apr|ma[iy]|jun|jul|aug|sep|o[ck]t|nov|de[cz])[a-zä]*\.?"
_DATE_END = re.compile(rf"(?:^|(?<=\s))(\d{{1,2}}[ -]{_MON}[ -]\d{{4}}|{_MON} \d{{1,2}}, ?\d{{4}}|\d{{4}}[-/]\d{{1,2}}[-/]\d{{1,2}}"
                       r"|\d{1,2}[./-]\d{1,2}[./-]\d{2,4})$", re.I)


def pdf_pair(line: str) -> tuple[str, str] | None:
    """(label, value) when a statement line ends in a value: the text after the first colon, else a date, else a money
    amount. The label loses its colon and trailing leader dots."""
    if ":" in line and (v := line.split(":", 1)[1].strip()):
        label = line.split(":", 1)[0]
    elif m := _DATE_END.search(line) or _MONEY_END.search(line):
        label, v = line[:m.start()], m.group(1)
    else:
        return None
    label = " ".join(label.rstrip(" .:·…_").split())
    return (label, v) if label else None


def _box(b) -> list[float] | None:
    return [round(float(x), 1) for x in b] if b else None


def _text_box(page, cell):
    """The extent of the text characters whose centre lies in the cell; the cell itself when it has none."""
    if not cell:
        return None
    x0, top, x1, bottom = cell
    ch = [c for c in page.chars if not c["text"].isspace()
          and x0 <= (c["x0"] + c["x1"]) / 2 <= x1 and top <= (c["top"] + c["bottom"]) / 2 <= bottom]
    if not ch:
        return cell
    return [min(c["x0"] for c in ch), min(c["top"] for c in ch), max(c["x1"] for c in ch), max(c["bottom"] for c in ch)]


def _clean(c) -> str:
    return " ".join(str(c or "").split())


def pdf_grid(data: bytes) -> dict:
    """A PDF as a grid. Table PDFs: the first table on a page whose first row has 4+ non-empty cells; later pages'
    tables with the same header are appended. Otherwise statement PDFs: label/value lines, one row per statement.
    Extra keys: "kind" ("table" or "statement"), "where" {source row: {column index: (page, cell, bbox)}} and
    "page_sizes" {page: [width, height]}. Rows are numbered from 1 (header_row 0). ValueError when refused."""
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect
    if b"%PDF-" not in data[:1024]:
        raise ValueError("Could not read the .pdf file.")
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if pdf.doc.encryption:
                raise ValueError("The PDF is password-protected.")
            if len(pdf.pages) > PDF_PAGES:
                raise ValueError(f"The PDF has more than {PDF_PAGES} pages.")
            if any(max(abs(float(b[2]) - float(b[0])), abs(float(b[3]) - float(b[1])), float(p.width), float(p.height)) > PDF_MAX_SIDE
                   for p in pdf.pages for b in [p.mediabox]):
                raise ValueError("A PDF page is larger than 200 inches.")
            _decode_all(pdf.doc)
            if sum(not ch["text"].isspace() for p in pdf.pages for ch in p.chars) < PDF_MIN_CHARS:
                raise ValueError("The PDF has no text layer (scanned?). Send a text PDF, CSV or Excel.")
            sizes = {n: [round(float(p.width), 1), round(float(p.height), 1)] for n, p in enumerate(pdf.pages, 1)}
            g = _pdf_table(pdf.pages) or _pdf_statements(pdf.pages)
    except ValueError:
        raise
    except Exception as e:
        if e.args and isinstance(e.args[0], PDFPasswordIncorrect):
            raise ValueError("The PDF is password-protected.") from None
        if e.args and isinstance(e.args[0], Expands):  # pdfplumber wraps what pdfminer raises while opening
            raise ValueError(EXPANDS) from None
        raise ValueError("Could not read the .pdf file.") from None
    if g is None or len(g["columns"]) < 2 or not g["rows"]:
        raise ValueError("No table or label/value lines found in the PDF.")
    check_headers([h for _, h in g["columns"]])
    if len(g["rows"]) > MAX_ROWS:
        raise TooBig(f"The file has more than {MAX_ROWS} rows.")
    return {"sheet": None, "header_row": 0, "page_sizes": sizes} | g


def _pdf_table(pages) -> dict | None:
    header, rows, where = None, [], {}
    for pno, page in enumerate(pages, 1):
        for t in page.find_tables():
            cells = t.extract()
            if not cells or sum(bool(_clean(c)) for c in cells[0]) < 4:
                continue
            head = [_clean(c) for c in cells[0]][:MAX_COLS]
            if header is None:
                header = head
            if [norm(h) for h in head] == [norm(h) for h in header]:
                for j, r in enumerate(cells[1:], 2):  # j: the row on this page, the header row being r1
                    r = [_clean(c) for c in r][:MAX_COLS]
                    if not any(r) or [norm(c) for c in r] == [norm(h) for h in header]:
                        continue  # blank, or the header repeated inside the table
                    rows.append((len(rows) + 1, r))
                    boxes = t.rows[j - 1].cells
                    where[len(rows)] = {c: (pno, f"p{pno}:r{j}c{c + 1}", _box(_text_box(page, boxes[c] if c < len(boxes) else None)))
                                        for c in range(len(r))}
            break  # the first qualifying table on a page
    if header is None:
        return None
    return {"kind": "table", "columns": [(i, h) for i, h in enumerate(header) if h], "rows": rows, "where": where}


def _pdf_statements(pages) -> dict:
    statements, first = [], None  # each statement: [(label, value, page, line, bbox)]
    for pno, page in enumerate(pages, 1):
        new_page = True
        for ln, line in enumerate(page.extract_text_lines(), 1):
            if not (p := pdf_pair(line["text"])):
                continue
            label, value = p
            if first is None or (new_page and norm(label) == first):
                first = first or norm(label)
                statements.append([])
            new_page = False
            chars = [c for c in line["chars"] if not c["text"].isspace()]
            mine = chars[max(0, len(chars) - len("".join(value.split()))):] or chars
            box = [min(c["x0"] for c in mine), min(c["top"] for c in mine), max(c["x1"] for c in mine), max(c["bottom"] for c in mine)]
            statements[-1].append((label, value, pno, ln, _box(box)))
    labels, rows, where = [], [], {}
    for n, st in enumerate(statements, 1):
        seen, cells = {}, {}
        for label, value, pno, ln, box in st:
            seen[label] = seen.get(label, 0) + 1
            name = label if seen[label] == 1 else f"{label} ({seen[label]})"
            if name not in labels:
                labels.append(name)
            cells[labels.index(name)] = (value, (pno, f"p{pno}:{ln}", box))
        rows.append((n, cells))
    return {"kind": "statement", "columns": list(enumerate(labels[:MAX_COLS])),
            "rows": [(n, [c[0] if (c := cells.get(i)) else None for i in range(min(len(labels), MAX_COLS))]) for n, cells in rows],
            "where": {n: {i: c[1] for i, c in cells.items() if i < MAX_COLS} for n, cells in rows}}


PNG_PIXELS = 4_000_000


def pdf_page_png(data: bytes, n: int) -> bytes | None:
    """Page n (1-based) as a PNG at most 1600 px wide and PNG_PIXELS in all, or None when there is no such page."""
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if not 1 <= n <= len(pdf.pages):
            return None
        page = pdf.pages[n - 1]
        w, h = float(page.width), float(page.height)
        if max(w, h) > PDF_MAX_SIDE:
            raise ValueError("A PDF page is larger than 200 inches.")
        scale = min(1600 / w, (PNG_PIXELS / (w * h)) ** 0.5)
        while math.ceil(w * scale) * math.ceil(h * scale) > PNG_PIXELS:  # pdfium rounds each side up
            scale *= 0.99
        buf = io.BytesIO()
        page.to_image(resolution=72 * scale).save(buf, format="PNG")
        return buf.getvalue()


def pdf_grid_json(data: bytes) -> str:
    """pdf_grid as JSON: what the PDF child sends back and the statement stores."""
    return json.dumps(pdf_grid(data))


def grid_load(stored: str) -> dict:
    """A grid back from pdf_grid_json."""
    g = json.loads(stored)
    return g | {"columns": [tuple(c) for c in g["columns"]], "rows": [tuple(r) for r in g["rows"]],
                "where": {int(n): {int(i): tuple(v) for i, v in w.items()} for n, w in g["where"].items()},
                "page_sizes": {int(p): v for p, v in g["page_sizes"].items()}}


def table(g: dict) -> tuple[list[str], list[tuple[int, dict, int]]]:
    """Headers and data rows of a grid as (row number below the header, {header: cell}, source row)."""
    return [h for _, h in g["columns"]], [(src - g["header_row"], {h: (r[i] if i < len(r) else None) for i, h in g["columns"]}, src)
                                          for src, r in g["rows"]]


def read_table(data: bytes, filename: str) -> tuple[list[str], list[tuple[int, dict, int]]]:
    """Headers and data rows as (row number below the header, {header: cell}, source row). ValueError when unreadable."""
    return table(grid(data, filename))


def parse_money(v, dec: str) -> Decimal:
    if isinstance(v, bool):
        raise ValueError
    if isinstance(v, (int, float)):
        return Decimal(str(v))
    s = text(v)
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[\s\u00a0'’$€£¥]|^[A-Z]{3}|[A-Z]{3}$", "", s.strip("()"))
    s = s.replace("," if dec == "." else ".", "")
    if dec == ",":
        s = s.replace(",", ".")
    if not re.fullmatch(r"[+-]?\d+(\.\d+)?", s):
        raise ValueError
    d = Decimal(s)
    return -d if neg else d


def parse_date(v, fmt: str) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return datetime.strptime(text(v), fmt).date()


def date_format_ok(fmt: str) -> bool:
    try:
        return "%" in fmt and datetime.strptime(date(2026, 3, 31).strftime(fmt), fmt).date() == date(2026, 3, 31)
    except ValueError:
        return False


def money_str(d) -> str:
    return str(Decimal(d).quantize(Decimal("0.01")))


def check_row(cells: dict, mapping: dict, date_format: str, dec: str) -> tuple[dict, list[tuple[str, str]]]:
    """Parsed values and problems as (rule code, reason). R5 (duplicates) needs file and tenant state: the caller adds it."""
    src = {t: s for s, t in mapping.items() if t}
    v, problems = {}, []
    label = lambda f: f.replace("_", " ")

    def bad(code, msg):
        problems.append((code, msg))

    for f in ("fund_name", "lp_name", "currency"):
        s = text(cells.get(src.get(f)))
        if s:
            v[f] = s.upper() if f == "currency" else s
        else:
            bad("R0_parse", f"{label(f).capitalize()} is blank.")
    raw = cells.get(src.get("as_of_date"))
    try:
        v["as_of_date"] = parse_date(raw, date_format)
    except (ValueError, TypeError):
        bad("R0_parse", f"As of date '{text(raw)}' does not match the format {date_format}.")
    for f in MONEY:
        raw = cells.get(src.get(f)) if src.get(f) else None
        if f == "recallable_distributions" and text(raw) == "":
            v[f] = Decimal(0)
            continue
        try:
            v[f] = parse_money(raw, dec)
        except (ValueError, InvalidOperation):
            bad("R0_parse", f"{label(f).capitalize()} is blank." if text(raw) == "" else
                f"{label(f).capitalize()} '{text(raw)}' is not a number.")
    has = lambda *fs: all(f in v for f in fs)
    if has("opening_nav", "period_contributions", "period_distributions", "period_gains", "nav"):
        want = v["opening_nav"] + v["period_contributions"] - v["period_distributions"] + v["period_gains"]
        if abs(want - v["nav"]) > TOLERANCE:
            bad("R1_roll_forward", f"Roll-forward is off by {money_str(v['nav'] - want)}: opening NAV + contributions - "
                                   f"distributions + gains = {money_str(want)}, but NAV is {money_str(v['nav'])}.")
    if has("commitment", "contributions", "recallable_distributions", "unfunded"):
        want = v["commitment"] - v["contributions"] + v["recallable_distributions"]
        if abs(want - v["unfunded"]) > TOLERANCE:
            bad("R2_unfunded", f"Unfunded is off by {money_str(v['unfunded'] - want)}: commitment - contributions + "
                               f"recallable = {money_str(want)}, but unfunded is {money_str(v['unfunded'])}.")
    if "as_of_date" in v and (v["as_of_date"].month, v["as_of_date"].day) not in QUARTER_ENDS:
        bad("R3_quarter_end", f"As of date {v['as_of_date'].isoformat()} is not a quarter end.")
    if "currency" in v and v["currency"] not in CURRENCIES:
        bad("R4_currency", f"Currency '{v['currency']}' is not one we accept.")
    for f in ("commitment", "contributions", "distributions", "nav"):
        if f in v and v[f] < 0:
            bad("R6_negative", f"{label(f).capitalize()} is negative ({money_str(v[f])}).")
    return v, problems


# ---- mapping suggestion ----

def _guess_date_format(values: list) -> str:
    strs = [text(x) for x in values if text(x) and not isinstance(x, (date, datetime))]
    for fmt in DATE_FORMATS:
        try:
            for s in strs:
                datetime.strptime(s, fmt)
            return fmt
        except ValueError:
            continue
    return DATE_FORMATS[0]


def _guess_decimal(values: list) -> str:
    votes = {".": 0, ",": 0}
    for x in values:
        if not isinstance(x, str):
            continue
        s = re.sub(r"[^\d.,]", "", x)
        last = max(s.rfind("."), s.rfind(","))
        if last < 0:
            continue
        sep, tail = s[last], len(s) - last - 1
        if s.count(sep) > 1 or tail == 3:  # repeated or 3 digits after: a thousands separator
            votes["," if sep == "." else "."] += 1
        else:
            votes[sep] += 1
    return "," if votes[","] > votes["."] else "."


def heuristic_suggest(headers: list[str], sample: list[dict]) -> dict:
    scored = []
    for h in headers:
        n = norm(h)
        if n in _LOOKUP:
            scored.append((1.0, h, _LOOKUP[n]))
        elif m := difflib.get_close_matches(n, list(_LOOKUP), n=1, cutoff=0.8):
            scored.append((difflib.SequenceMatcher(None, n, m[0]).ratio(), h, _LOOKUP[m[0]]))
    mapping, used = {h: None for h in headers}, set()
    for _, h, t in sorted(scored, key=lambda x: -x[0]):
        if t not in used:
            mapping[h], used = t, used | {t}
    col = lambda t: [r.get(h) for h, tt in mapping.items() if tt == t for r in sample]
    return {"mapping": mapping, "date_format": _guess_date_format(col("as_of_date")),
            "decimal": _guess_decimal([x for f in MONEY for x in col(f)]), "suggested_by": "heuristic"}


def llm_suggest(api_key: str, base_url: str, model: str, headers: list[str], sample: list[dict],
                transport: httpx.BaseTransport | None = None) -> dict | None:
    """Ask an OpenAI-compatible model. Only headers and up to 3 sample rows leave the app; the answer is checked.
    None for an answer that is not usable (the caller then uses the heuristic); network errors raise."""
    rows = [[text(r.get(h)) for h in headers] for r in sample[:3]]
    prompt = ("Map these spreadsheet columns from a private-fund capital account statement to target fields. "
              f"Targets: {FIELDS}. Reply with JSON only: {{\"mapping\": {{header: target or null}}, "
              "\"date_format\": python strptime format, \"decimal\": \".\" or \",\"}}.\n"
              f"Headers: {json.dumps(headers)}\nSample rows: {json.dumps(rows)}")
    import httpx
    with httpx.Client(transport=transport, timeout=20) as c:
        r = c.post(f"{base_url.rstrip('/')}/chat/completions", headers={"Authorization": f"Bearer {api_key}"},
                   json={"model": model, "temperature": 0, "response_format": {"type": "json_object"},
                         "messages": [{"role": "system", "content": "You answer with one JSON object and nothing else."},
                                      {"role": "user", "content": prompt}]})
    r.raise_for_status()
    try:
        content = r.json()["choices"][0]["message"]["content"].strip()
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)  # some models wrap JSON in a code fence
        out = json.loads(content)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None
    if not isinstance(out, dict):
        return None
    m, fmt, dec = out.get("mapping"), out.get("date_format"), out.get("decimal")
    if not isinstance(m, dict) or dec not in (".", ",") or not isinstance(fmt, str) or not date_format_ok(fmt):
        return None
    mapping, used = {h: None for h in headers}, set()
    for h, t in m.items():
        if h in mapping and t in FIELDS and t not in used:
            mapping[h], used = t, used | {t}
    dates = [r.get(h) for r in sample for h, t in mapping.items() if t == "as_of_date"]
    try:
        [datetime.strptime(text(s), fmt) for s in dates if text(s) and not isinstance(s, (date, datetime))]
    except ValueError:
        return None
    return {"mapping": mapping, "date_format": fmt, "decimal": dec, "suggested_by": "llm"}
