"""One check per rule, on ingest.check_row directly (R5 needs file state, so it is tested through the API)."""
from decimal import Decimal

from conftest import GOOD, HEAD, csv_bytes, load
from hub import ingest

MAP = dict(zip(HEAD, ingest.REQUIRED))


def check(**over):
    cells = dict(zip(HEAD, GOOD))
    for k, v in over.items():
        cells[k] = v
    return ingest.check_row(cells, MAP, "%Y-%m-%d", ".")


def codes(res):
    return sorted({c for c, _ in res[1]})


def test_clean_row_passes():
    v, problems = check()
    assert problems == [] and v["nav"] == Decimal("550") and v["recallable_distributions"] == 0


def test_r0_parse_blank_and_bad_number():
    assert codes(check(**{"Fund": ""})) == ["R0_parse"]
    assert codes(check(**{"Commitment": "12abc"})) == ["R0_parse"]
    assert codes(check(**{"Date": "31/03/2026"})) == ["R0_parse"]


def test_r1_roll_forward_with_tolerance():
    assert codes(check(**{"NAV": "551.00"})) == []          # within 1.00
    res = check(**{"NAV": "552.50"})
    assert codes(res) == ["R1_roll_forward"] and "2.50" in res[1][0][1]


def test_r2_unfunded():
    assert codes(check(**{"Unfunded": "450"})) == ["R2_unfunded"]


def test_r3_quarter_end():
    assert codes(check(**{"Date": "2026-05-15"})) == ["R3_quarter_end"]
    for d in ("2026-06-30", "2026-09-30", "2026-12-31"):
        assert codes(check(**{"Date": d})) == []


def test_r4_currency():
    assert codes(check(**{"Ccy": "XYZ"})) == ["R4_currency"]
    assert codes(check(**{"Ccy": "eur"})) == []


def test_r6_negative_and_every_rule_listed():
    res = check(**{"Commitment": "(1000)", "Unfunded": "-1600", "Date": "2026-02-01"})
    assert codes(res) == ["R3_quarter_end", "R6_negative"]
    assert len(res[1]) == 2


def test_r5_duplicate_in_file_and_across_statements(login):
    c = login()
    j = load(c, csv_bytes(GOOD, GOOD))
    assert (j["positions"], j["exceptions"]) == (1, 1)
    ex = c.get("/api/exceptions").json()[0]
    assert ex["rules"] == ["R5_duplicate"] and ex["row_number"] == 2
    other = GOOD[:1] + ["LP Two"] + GOOD[2:]
    j = load(c, csv_bytes(other, GOOD), name="b.csv")  # saved mapping, GOOD already loaded
    assert (j["positions"], j["exceptions"]) == (1, 1)


def test_number_parsing():
    p = ingest.parse_money
    assert p("(1,234.50)", ".") == Decimal("-1234.50")
    assert p("1.234.567,89", ",") == Decimal("1234567.89")
    assert p("$ 1 000.00", ".") == Decimal("1000.00")
    assert p("EUR 12,5", ",") == Decimal("12.5")
    assert p(1250000.5, ".") == Decimal("1250000.5")
    for bad in ("", "abc", "1.2.3", "1,234.56.7"):
        try:
            p(bad, ".")
            raise AssertionError(bad)
        except ValueError:
            pass


def test_heuristic_suggests_german_headers_formats():
    headers = ["Fonds", "Anleger", "Stichtag", "Währung", "Zeichnungsbetrag", "Einzahlungen kumuliert",
               "Ausschüttungen kumuliert", "NAV Ende", "Offene Zusage", "NAV Anfang", "Einzahlungen Periode",
               "Ausschüttungen Periode", "Wertänderung Periode", "Bemerkung"]
    row = ["F", "L", "30.06.2026", "EUR", "1.000.000,00", "600.000,00", "1,00", "2,00", "3,00", "4,00", "5,00", "6,00", "7,00", "x"]
    s = ingest.heuristic_suggest(headers, [dict(zip(headers, row))])
    assert set(ingest.REQUIRED) <= set(s["mapping"].values())
    assert s["mapping"]["Bemerkung"] is None
    assert (s["date_format"], s["decimal"], s["suggested_by"]) == ("%d.%m.%Y", ",", "heuristic")
