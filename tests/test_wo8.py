"""WO-8: drill to source cell. Every loaded figure points at the cell it was read from in the original file."""
import io
from datetime import datetime

import openpyxl
import pytest

from conftest import GOOD, HEAD, SAMPLES, csv_bytes, load, upload

FILLERS = [f"Note {i}" for i in range(1, 14)]
# A Fund, B Investor, C (no header), D Date, E Ccy, F..R notes, S Commitment ... AA Period Gains
COLS = HEAD[:2] + [""] + HEAD[2:4] + FILLERS + HEAD[4:]


def line(vals, notes=None, blank=""):
    cells = vals[:2] + [blank] + vals[2:4] + (notes or ["n"] * 13) + vals[4:]
    return ",".join(f'"{c}"' if ("," in c or "\n" in c) else c for c in cells)


def tricky_csv() -> bytes:
    rows = [
        "",                                   # 1 blank
        ",,,",                                # 2 blank (only separators)
        ",".join(COLS),                       # 3 header
        line(["Fund A", "LP One", "2026-03-31", "USD", "1,000.00"] + GOOD[5:],
             notes=["two\nlines"] + ["n"] * 12),                                                   # 4 (two physical lines)
        line(["Fund A", "LP Two"] + GOOD[2:]),                                                      # 5
        line(["Fund A", "LP Three"] + GOOD[2:7] + ["n/a"] + GOOD[8:]),                              # 6: NAV fails
        line(["Fund A", "LP Four"] + GOOD[2:]),                                                     # 7
        line(["Fund A", "LP Five"] + GOOD[2:]),                                                     # 8
        ",,,,",                                                                                     # 9 blank
        line(["Fund A", "LP Six"] + GOOD[2:]),                                                      # 10
    ]
    return ("\n".join(rows) + "\n").encode()


def pos(c, lp):
    return next(p for p in c.get("/api/positions").json() if p["lp_name"] == lp)


@pytest.fixture
def tricky(login):
    c = login()
    s = load(c, tricky_csv(), name="tricky.csv")
    assert s["positions"] == 5 and s["exceptions"] == 1, s
    return c, s


def test_csv_rows_and_columns(tricky):
    c, s = tricky
    p = pos(c, "LP One")
    assert p["source_row"] == 4 and pos(c, "LP Two")["source_row"] == 5 and pos(c, "LP Six")["source_row"] == 10
    src = c.get(f"/api/positions/{p['id']}/source").json()
    assert {k: src[k] for k in ("position_id", "statement_id", "filename", "administrator", "sheet", "source_row")} == {
        "position_id": p["id"], "statement_id": s["id"], "filename": "tricky.csv", "administrator": "Test Admin",
        "sheet": None, "source_row": 4}
    f = src["fields"]
    assert f["fund_name"] == {"cell": "A4", "column": "A", "header": "Fund", "raw": "Fund A", "value": "Fund A"}
    assert f["as_of_date"]["cell"] == "D4"  # C has no header but still counts
    assert f["period_gains"]["cell"] == "AA4"  # past Z
    assert f["commitment"] == {"cell": "S4", "column": "S", "header": "Commitment", "raw": "1,000.00", "value": "1000.00"}
    assert f["nav"]["raw"] == "550" and f["nav"]["value"] == "550.00" and f["nav"]["value"] == p["nav"]  # raw vs value
    assert "recallable_distributions" not in f  # not mapped in this file
    cols = src["context"]["columns"]
    assert cols[:4] == [{"column": "A", "header": "Fund"}, {"column": "B", "header": "Investor"}, {"column": "C", "header": ""},
                        {"column": "D", "header": "Date"}]  # the blank-header column is listed, so letters line up
    assert cols[-1] == {"column": "AA", "header": "Period Gains"} and len(cols) == len(COLS) == 27


def test_context_window_at_the_top_and_the_bottom(tricky):
    c, _ = tricky
    top = c.get(f"/api/positions/{pos(c, 'LP One')['id']}/source").json()["context"]["rows"]
    assert [r["source_row"] for r in top] == [4, 5, 6]  # nothing before the first data row: the header never shows
    assert top[0]["cells"][5] == "two\nlines" and top[0]["cells"][4] == "USD" and top[0]["cells"][2] is None
    assert len(top[0]["cells"]) == len(COLS)
    bottom = c.get(f"/api/positions/{pos(c, 'LP Six')['id']}/source").json()["context"]["rows"]
    assert [r["source_row"] for r in bottom] == [7, 8, 10]  # the blank row 9 is skipped
    mid = c.get(f"/api/positions/{pos(c, 'LP Four')['id']}/source").json()["context"]["rows"]
    assert [r["source_row"] for r in mid] == [5, 6, 7, 8, 10]


def test_exception_source_has_problems_and_failed_field_null(tricky):
    c, _ = tricky
    ex = c.get("/api/exceptions").json()[0]
    assert ex["source_row"] == 6 and ex["row_number"] == 3  # row_number unchanged: rows below the header
    src = c.get(f"/api/exceptions/{ex['id']}/source").json()
    assert src["exception_id"] == ex["id"] and "position_id" not in src and src["source_row"] == 6
    assert src["fields"]["nav"] == {"cell": "V6", "column": "V", "header": "NAV", "raw": "n/a", "value": None}
    assert src["fields"]["commitment"]["value"] == "1000.00" and src["fields"]["lp_name"]["value"] == "LP Three"
    assert [p[0] for p in src["problems"]] == ["R0_parse"] and "n/a" in src["problems"][0][1]


def test_decimal_comma_file(login):
    c = login()
    data = ("Fonds;Anleger;Datum;Whg;Zusage;Eingezahlt;Ausschüttungen;NAV;Offen;NAV Anfang;Einzahlungen;Auszahlungen;Ergebnis\n"
            "Fund B;LP One;2026-03-31;EUR;1.000,00;600,00;100,00;550,50;400,00;500,00;60,00;10,00;0,50\n").encode()
    j = upload(c, data, name="de.csv", administrator="Komma KVG").json()
    m = dict(zip(j["headers"], ["fund_name", "lp_name", "as_of_date", "currency", "commitment", "contributions", "distributions",
                                "nav", "unfunded", "opening_nav", "period_contributions", "period_distributions", "period_gains"]))
    r = c.post(f"/api/statements/{j['id']}/mapping", json={"mapping": m, "date_format": "%Y-%m-%d", "decimal": ","})
    assert r.json()["positions"] == 1, r.json()
    f = c.get(f"/api/positions/{pos(c, 'LP One')['id']}/source").json()["fields"]
    assert f["nav"] == {"cell": "H2", "column": "H", "header": "NAV", "raw": "550,50", "value": "550.50"}
    assert f["commitment"]["raw"] == "1.000,00" and f["commitment"]["value"] == "1000.00"


def test_xlsx_rows_columns_and_sheet(login):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Capital accounts"
    head = HEAD[:3] + [None] + HEAD[3:]  # D has no header
    for j, h in enumerate(head, 1):
        ws.cell(row=3, column=j, value=h)  # rows 1 and 2 are empty
    vals = ["Fund X", "LP One", datetime(2026, 3, 31), None, "USD", 1000, 600, 100, 550.25, 400, 500, 60, 10, 0.25]
    for j, v in enumerate(vals, 1):
        ws.cell(row=4, column=j, value=v)
    for j, v in enumerate(["Fund X", "LP Two"] + vals[2:], 1):
        ws.cell(row=6, column=j, value=v)  # row 5 is empty
    buf = io.BytesIO()
    wb.save(buf)
    c = login()
    load(c, buf.getvalue(), name="book.xlsx")
    one, two = pos(c, "LP One"), pos(c, "LP Two")
    assert one["source_row"] == 4 and two["source_row"] == 6
    src = c.get(f"/api/positions/{one['id']}/source").json()
    assert src["sheet"] == "Capital accounts"
    assert src["fields"]["as_of_date"] == {"cell": "C4", "column": "C", "header": "Date", "raw": "2026-03-31", "value": "2026-03-31"}
    assert src["fields"]["currency"]["cell"] == "E4" and src["fields"]["nav"] == {
        "cell": "I4", "column": "I", "header": "NAV", "raw": "550.25", "value": "550.25"}
    assert [r["source_row"] for r in src["context"]["rows"]] == [4, 6]
    assert [c["header"] for c in src["context"]["columns"]][3] == "" and src["context"]["rows"][0]["cells"][3] is None


def test_old_mapping_kept_after_the_administrator_changes_it(login):
    c = login()
    load(c, csv_bytes(GOOD), name="q1.csv")
    old = pos(c, "LP One")
    moved = ["NAV"] + [h for h in HEAD if h != "NAV"]  # same columns, NAV moved to A: loads with the saved mapping
    row2 = ["550"] + [v for h, v in zip(HEAD, GOOD[:2] + ["2026-06-30"] + GOOD[3:]) if h != "NAV"]
    assert upload(c, csv_bytes(row2, head=moved), name="q2.csv").json()["status"] == "processed"
    renamed = [h if h != "NAV" else "Closing NAV" for h in HEAD]  # drift: confirm a new mapping for the administrator
    j = upload(c, csv_bytes(GOOD[:2] + ["2026-09-30"] + GOOD[3:], head=renamed), name="q3.csv").json()
    assert c.post(f"/api/statements/{j['id']}/mapping", json=j["suggestion"]).json()["status"] == "processed"
    f = c.get(f"/api/positions/{old['id']}/source").json()["fields"]["nav"]
    assert f == {"cell": "H2", "column": "H", "header": "NAV", "raw": "550", "value": "550.00"}
    q2 = next(p for p in c.get("/api/positions").json() if p["as_of_date"] == "2026-06-30")
    assert c.get(f"/api/positions/{q2['id']}/source").json()["fields"]["nav"]["cell"] == "A2"


def test_rows_loaded_before_this_version_say_so(tricky, app):
    c, _ = tricky
    p, ex = pos(c, "LP One"), c.get("/api/exceptions").json()[0]
    with app.state.lock:
        app.state.con.execute("UPDATE positions SET source_row = NULL WHERE id = ?", (p["id"],))
        app.state.con.execute("UPDATE exceptions SET source_row = NULL WHERE id = ?", (ex["id"],))
        app.state.con.commit()
    assert pos(c, "LP One")["source_row"] is None
    for url in (f"/api/positions/{p['id']}/source", f"/api/exceptions/{ex['id']}/source"):
        r = c.get(url)
        assert r.status_code == 404 and r.json()["detail"] == "Source not recorded for rows loaded before this version."
    assert c.get("/api/positions/99999/source").status_code == 404


def test_download_original(login):
    c = login()
    data = tricky_csv()
    s = load(c, data, name="Q2 statement (final).csv")
    r = c.get(f"/api/statements/{s['id']}/file")
    assert r.status_code == 200 and r.content == data
    assert r.headers["content-type"] == "application/octet-stream" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-disposition"] == ('attachment; filename="Q2 statement _final_.csv"; '
                                                "filename*=UTF-8''Q2%20statement%20%28final%29.csv")  # WO-9 added filename*
    e = [e for e in c.get("/api/audit").json() if e["type"] == "file_downloaded"]
    assert [x["payload"] for x in e] == [{"statement_id": s["id"], "filename": "Q2 statement (final).csv"}]
    w = upload(c, csv_bytes(GOOD, head=HEAD[:-1] + ["Other"]), name="mistake.csv", administrator="Other Admin").json()
    c.post(f"/api/statements/{w['id']}/discard")
    assert c.get(f"/api/statements/{w['id']}/file").content == csv_bytes(GOOD, head=HEAD[:-1] + ["Other"])


def test_tenants_are_separate_and_any_role_may_look(tricky, login):
    c, s = tricky
    p, ex = pos(c, "LP One"), c.get("/api/exceptions").json()[0]
    urls = [f"/api/positions/{p['id']}/source", f"/api/exceptions/{ex['id']}/source", f"/api/statements/{s['id']}/file"]
    other = login(user="bo", tenant="globex", role="admin")
    viewer = login(user="vi", role="read_only")
    for url in urls:
        assert other.get(url).status_code == 404, url
        assert viewer.get(url).status_code == 200, url


def test_rollforward_reference_position(login):
    c = login()
    for q in ("2026Q2", "2026Q3"):
        f = SAMPLES / f"larchwick_fund_services_{q}.csv"
        load(c, f.read_bytes(), name=f.name, administrator="Larchwick Fund Services")
    fund, lp = "Quillfield Growth Partners III", "Ashwell County Pension Scheme"
    j = c.get("/api/rollforward", params={"fund": fund, "lp": lp, "reference_date": "2026-06-30", "close_date": "2026-12-31"}).json()
    ref = next(p for p in c.get("/api/positions").json() if p["lp_name"] == lp and p["as_of_date"] == "2026-06-30"
               and p["fund_name"] == fund)
    assert j["reference_position_id"] == ref["id"]
    src = c.get(f"/api/positions/{ref['id']}/source").json()
    assert src["fields"]["nav"]["value"] == j["nav_reference"]


def test_blank_mapped_cell_has_null_value_even_if_stored_as_zero(login):
    c = login()
    load(c, csv_bytes(GOOD + [""], head=HEAD + ["Recallable"]))  # recallable is mapped but blank: stored as 0.00
    p = pos(c, "LP One")
    assert p["recallable_distributions"] == "0.00"
    f = c.get(f"/api/positions/{p['id']}/source").json()["fields"]["recallable_distributions"]
    assert f == {"cell": "N2", "column": "N", "header": "Recallable", "raw": "", "value": None}
