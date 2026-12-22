"""Read a statement file, suggest a column mapping, parse values and check each row against the rules."""
from __future__ import annotations

import csv
import difflib
import io
import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import httpx
import openpyxl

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

    sheet = None
    if filename.lower().endswith(".xlsx"):
        try:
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
    headers = [h for _, h in cols]
    if not headers:
        raise ValueError("The first row has no column headers.")
    if long := next((h for h in headers if len(h) > MAX_HEADER), None):
        raise ValueError(f"Column name too long: {long[:40]}... (over {MAX_HEADER} characters).")
    if len(set(headers)) != len(headers):
        raise ValueError("Two columns have the same header.")
    return {"sheet": sheet, "header_row": top + 1, "columns": cols,
            "rows": [(i + 1, r) for i, r in enumerate(raw) if i > top and not blank(r)]}


def read_table(data: bytes, filename: str) -> tuple[list[str], list[tuple[int, dict, int]]]:
    """Headers and data rows as (row number below the header, {header: cell}, source row). ValueError when unreadable."""
    g = grid(data, filename)
    return [h for _, h in g["columns"]], [(src - g["header_row"], {h: (r[i] if i < len(r) else None) for i, h in g["columns"]}, src)
                                          for src, r in g["rows"]]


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
