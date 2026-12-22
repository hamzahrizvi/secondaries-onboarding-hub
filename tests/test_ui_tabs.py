"""Tab links in a real browser (Edge via Playwright, the one fixed profile folder). Skipped when Playwright or
Edge is not installed (CI), or when another Edge already has the profile open."""
import os
import pathlib
import tempfile

import httpx
import pytest

from conftest import live_server
from hub.main import create_app

PROFILE = os.environ.get("HUB_EDGE_PROFILE") or os.path.join(tempfile.gettempdir(), "cv-edge-profile")  # never another folder: each one costs ~200 MB
sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def page(tmp_path):
    with live_server(create_app(str(tmp_path / "ui.db"), dev_login=True)) as base, sync_api.sync_playwright() as p:
        try:
            ctx = p.chromium.launch_persistent_context(PROFILE, channel="msedge", headless=True,
                                                       viewport={"width": 646, "height": 742})
        except sync_api.Error as e:
            pytest.skip(f"Edge not available or profile in use: {str(e).splitlines()[0]}")
        try:
            ctx.clear_cookies()
            pg = ctx.pages[0] if ctx.pages else ctx.new_page()
            pg.errors = []
            pg.on("pageerror", lambda e: pg.errors.append(str(e)))
            # a CSP violation or script error shows up as a console error; the 401 is /auth/me before sign-in
            pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" and "401" not in m.text else None)
            pg.base = base
            yield pg
        finally:
            ctx.close()  # closes Edge: one Edge at a time on the profile


def sign_in(pg, role="analyst"):
    pg.fill("#devForm [name=user]", "ana")
    pg.fill("#devForm [name=tenant]", "acme")
    pg.select_option("#devForm [name=role]", role)
    pg.click("#devForm button")
    pg.wait_for_selector("#app:not([hidden])")


def on(pg, tab):
    pg.wait_for_selector(f"section#t-{tab}.on")
    assert pg.evaluate("location.hash") == f"#{tab}"
    assert pg.locator("section.on").count() == 1
    assert pg.locator(f'nav .tab.on[data-t="{tab}"]').count() == 1


def test_tab_links_history_and_fallback(page):
    pg = page
    pg.goto(pg.base + "/#exceptions")  # deep link while signed out: login first, then the tab asked for
    pg.wait_for_selector("#devForm:not([hidden])")
    assert pg.is_hidden("#app")
    sign_in(pg)
    on(pg, "exceptions")

    pg.click('nav .tab[data-t="audit"]')
    on(pg, "audit")
    pg.click('nav .tab[data-t="portfolio"]')
    on(pg, "portfolio")
    pg.go_back()
    on(pg, "audit")
    pg.go_back()
    on(pg, "exceptions")
    pg.go_forward()
    on(pg, "audit")

    pg.evaluate("location.hash = 'mapping'")  # hash change without a click
    on(pg, "mapping")
    pg.goto(pg.base + "/#no-such-tab")  # unknown hash falls back to Upload
    on(pg, "upload")
    pg.goto(pg.base + "/#portfolio")  # first load of a deep link while signed in
    on(pg, "portfolio")

    for tab in ("upload", "mapping", "exceptions", "portfolio", "pricing", "monitoring", "audit", "settings"):  # no page scroll at 646 x 742
        pg.click(f'nav .tab[data-t="{tab}"]')
        on(pg, tab)
        assert pg.evaluate("document.documentElement.scrollHeight <= innerHeight && document.documentElement.scrollWidth <= innerWidth"), tab
    assert pg.errors == []


def test_hash_change_while_signed_out_lands_after_sign_in(page):
    pg = page
    pg.goto(pg.base + "/")
    sign_in(pg)
    on(pg, "upload")
    pg.click("#logout")
    pg.wait_for_selector("#devForm:not([hidden])")
    pg.evaluate("location.hash = 'audit'")
    pg.wait_for_timeout(200)
    assert pg.is_hidden("#app")  # still the login, not the tab
    sign_in(pg, role="read_only")
    on(pg, "audit")
    assert pg.errors == []


def test_hold_to_confirm_and_switch(page):
    """Confirm and load acts only when held (mouse or Space); a settings switch flips at once."""
    pg = page
    pg.goto(pg.base + "/")
    sign_in(pg, role="admin")
    pg.fill("#upForm [name=administrator]", "Larchwick Fund Services")
    sample = pathlib.Path(__file__).resolve().parent.parent / "samples" / "larchwick_fund_services_2026Q2.csv"
    pg.set_input_files("#upForm [name=file]", str(sample))
    pg.click("#upForm button")
    pg.wait_for_selector("section#t-mapping.on #mapRows select")
    pg.click("#mapGo")  # a plain click does nothing
    pg.wait_for_timeout(600)
    assert pg.locator(".toast.ok").count() == 0
    pg.focus("#mapGo")
    pg.keyboard.down(" ")
    pg.wait_for_timeout(1300)
    pg.keyboard.up(" ")
    pg.locator(".toast.ok", has_text="Saved and loaded").wait_for()
    pg.click('nav .tab[data-t="settings"]')
    on(pg, "settings")
    pg.wait_for_selector('#swTwo[aria-checked="false"]:not([disabled])')
    pg.click("#swTwo")
    assert pg.get_attribute("#swTwo", "aria-checked") == "true"  # before the server has answered
    pg.locator(".toast.ok", has_text="Two people").wait_for()
    assert pg.is_visible('nav .tab[data-t="approvals"]')
    assert pg.errors == []


def test_pricing_live_bid_matches_saved(page):
    """Two Larchwick quarters loaded: the waterfall shows the roll-forward, the bid readouts update while typing and
    agree to the cent with what the server stores, a notice added in the sheet moves the adjusted NAV."""
    pg = page
    two_quarters(pg)
    pricing(pg)
    pg.locator("#prFall", has_text="14,875,000.50").wait_for()  # 14,625,000.50 + 500k - 250k
    assert pg.locator("#prFlows .tr").count() == 2

    pg.click("#prView [data-v=bid]")  # 646 wide: one column, the toggle picks Bid
    pg.fill("#bidForm [name=bidder]", "Harbour Lane")
    pg.fill("#bidForm [name=pct]", "92.5")
    assert pg.text_content("#bdSettle") == "13,778,125.46"
    assert pg.text_content("#bdImp") == "92.63%"
    pg.click("#bidForm button[type=submit]")
    pg.locator(".toast.ok", has_text="Bid saved").wait_for()
    pg.wait_for_selector("#prBids .tr")
    assert "13,778,125.46" in pg.text_content("#prBids") and "92.63%" in pg.text_content("#prBids")
    assert pg.evaluate("document.documentElement.scrollHeight <= innerHeight && document.documentElement.scrollWidth <= innerWidth")

    pg.click("#prView [data-v=roll]")
    pg.click("#prAdd")
    pg.fill("#cfAmt", "120,000")
    pg.fill("#cfDate", "2026-11-15")
    pg.click("#cfForm button[type=submit]")
    pg.locator(".toast.ok", has_text="Notice added").wait_for()
    pg.locator("#prFall", has_text="14,995,000.50").wait_for()
    assert "manual:" in pg.text_content("#prFlows")
    assert pg.errors == []


SAMPLE = pathlib.Path(__file__).resolve().parent.parent / "samples"


def two_quarters(pg):
    pg.goto(pg.base + "/")
    sign_in(pg)
    cookies = {c["name"]: c["value"] for c in pg.context.cookies()}
    with httpx.Client(base_url=pg.base, cookies=cookies) as c:
        for q in ("2026Q2", "2026Q3"):
            f = SAMPLE / f"larchwick_fund_services_{q}.csv"
            j = c.post("/api/statements", files={"file": (f.name, f.read_bytes())}, data={"administrator": "Larchwick Fund Services"}).json()
            if j["status"] == "needs_mapping":
                j = c.post(f"/api/statements/{j['id']}/mapping", json=j["suggestion"]).json()
            assert j["status"] == "processed", j


def pricing(pg, ref="2026-06-30", close="2026-12-31"):
    """Open Pricing, pick the interest in the two-line picker, set both dates through the native date inputs."""
    pg.click('nav .tab[data-t="pricing"]')
    on(pg, "pricing")
    pg.click("#prPick")
    pg.click("#sheet button[data-k]:has-text('Quillfield Growth Partners III'):has-text('Ashwell County Pension Scheme')")
    assert "Ashwell County Pension Scheme" in pg.text_content("#prPick small")  # the LP on its own line
    for sel, v in (("#prRef", ref), ("#prClose", close)):
        pg.fill(sel, v)
        pg.dispatch_event(sel, "change")


def test_double_submit_sends_one_request_and_errors_clear_the_waterfall(page):
    pg = page
    two_quarters(pg)
    pricing(pg)
    pg.locator("#prFall", has_text="14,875,000.50").wait_for()
    posts = []
    pg.on("request", lambda r: posts.append(r.url) if r.method == "POST" and r.url.endswith("/api/bids") else None)
    pg.click("#prView [data-v=bid]")
    pg.fill("#bidForm [name=bidder]", "Harbour Lane")
    pg.fill("#bidForm [name=pct]", "92.5")
    pg.dblclick("#bidForm button[type=submit]")
    pg.keyboard.press("Enter")
    pg.locator(".toast.ok", has_text="Bid saved").wait_for()
    pg.wait_for_timeout(400)
    assert len(posts) == 1 and pg.locator("#prBids .tr").count() == 1 and pg.locator(".toast.bad").count() == 0

    pg.fill("#bidForm [name=bidder]", "Oakmere")  # a premium bid: chip in the box, warning above 120%, chip in the list
    pg.fill("#bidForm [name=pct]", "125")
    assert pg.is_visible("#bdPremium") and "120%" in pg.text_content("#bidMsg")
    pg.click("#bidForm button[type=submit]")
    pg.locator("#prBids .tr", has_text="Oakmere").wait_for()
    assert pg.locator("#prBids .tr:has-text('Oakmere') .pill", has_text="premium").count() == 1
    assert pg.locator("#prBids .tr:has-text('Harbour Lane') .pill").count() == 0

    pg.click("#prView [data-v=roll]")  # closing before the reference date: no stale figures, the reason in place
    pg.fill("#prClose", "2026-03-31")
    pg.dispatch_event("#prClose", "change")
    pg.locator("#prFall .err", has_text="The closing date is before the reference date.").wait_for()
    assert "14,875,000.50" not in pg.text_content("#prFall") and pg.text_content("#prFlows") == ""
    assert [e for e in pg.errors if "status of 422" not in e] == []  # the browser logs the 422s asked for above


def test_discard_on_mapping_and_waiting_reupload(page):
    pg = page
    pg.goto(pg.base + "/")
    sign_in(pg)
    f = str(SAMPLE / "larchwick_fund_services_2026Q2.csv")
    pg.fill("#upForm [name=administrator]", "Larchwick Fund Services")
    pg.set_input_files("#upForm [name=file]", f)
    pg.click("#upForm button")
    pg.wait_for_selector("section#t-mapping.on #mapRows select")
    pg.click('nav .tab[data-t="upload"]')  # the same file again while it waits: straight back to Mapping
    pg.fill("#upForm [name=administrator]", "Larchwick Fund Services")
    pg.set_input_files("#upForm [name=file]", f)
    pg.click("#upForm button")
    pg.locator(".toast", has_text="Already uploaded and waiting for mapping").wait_for()
    on(pg, "mapping")
    pg.click("#mapDrop")  # a plain click does nothing
    pg.wait_for_timeout(500)
    assert pg.locator(".toast", has_text="discarded").count() == 0
    pg.hover("#mapDrop")
    pg.mouse.down()
    pg.wait_for_timeout(1300)
    pg.mouse.up()
    pg.locator(".toast.ok", has_text="discarded").wait_for()
    pg.wait_for_selector("#mapGo[disabled]")
    assert pg.locator(".toast").count() <= 2
    assert pg.errors == []


def test_read_only_upload_inputs_are_disabled(page):
    pg = page
    pg.goto(pg.base + "/")
    sign_in(pg, role="read_only")
    for sel in ("#upForm [name=administrator]", "#upForm [name=file]", "#upForm button"):
        assert pg.is_disabled(sel), sel
    assert pg.errors == []


def test_column_drift_banner_tags_and_monitoring(page):
    """Larchwick Q2 and Q3 loaded; Q4 renamed a column and added one: amber result, Mapping opens on it with the
    banner and tags, the page still fits, confirming loads it and Monitoring counts the drift."""
    pg = page
    two_quarters(pg)
    pg.fill("#upForm [name=administrator]", "Larchwick Fund Services")
    pg.set_input_files("#upForm [name=file]", str(SAMPLE / "larchwick_fund_services_2026Q4.csv"))
    pg.click("#upForm button")
    pg.locator(".toast.warn", has_text="Columns changed: check the mapping.").wait_for()
    on(pg, "mapping")
    pg.locator("#mapDrift", has_text="Columns changed since the last file from Larchwick Fund Services").wait_for()
    assert pg.locator("#mapDrift .pill").all_text_contents() == ["+1 added", "1 renamed"]
    assert pg.locator(".map-row:has-text('Management Fees (Period)') .pill").text_content() == "new"
    assert pg.locator(".map-row:has-text('Closing NAV') .pill").text_content() == "was Ending NAV"
    assert pg.locator(".map-row:has-text('Closing NAV') select").input_value() == "nav"
    assert pg.evaluate("document.documentElement.scrollHeight <= innerHeight && document.documentElement.scrollWidth <= innerWidth")
    pg.hover("#mapGo")
    pg.mouse.down()
    pg.wait_for_timeout(1300)
    pg.mouse.up()
    pg.locator(".toast.ok", has_text="Saved and loaded").wait_for()
    assert pg.is_hidden("#mapDrift")
    pg.click('nav .tab[data-t="monitoring"]')
    on(pg, "monitoring")
    pg.locator("#moAdmins .tr", has_text="Columns changed once").wait_for()
    assert "Larchwick Fund Services" in pg.text_content("#moAdmins .tr:has-text('Columns changed once')")
    assert pg.errors == []


def test_source_panel_from_portfolio_exceptions_and_pricing(page):
    """The Source panel opens from a Portfolio row, an Exceptions row and Pricing's NAV at reference; it shows the
    cell, what the file says, escapes raw text, fits the window and downloads the original."""
    pg = page
    two_quarters(pg)
    cookies = {c["name"]: c["value"] for c in pg.context.cookies()}
    with httpx.Client(base_url=pg.base, cookies=cookies) as c:  # a row with markup in a cell and a failing NAV
        head = "Fund,Investor,Date,Ccy,Commitment,Paid In,Distributions,NAV,Unfunded,Opening NAV,Period Contributions,Period Distributions,Period Gains"
        body = (head + "\n<b>Fund</b> Q,LP One,2026-03-31,USD,1000,600,100,n/a,400,500,60,10,0\n").encode()
        j = c.post("/api/statements", files={"file": ("x.csv", body)}, data={"administrator": "Test Admin"}).json()
        c.post(f"/api/statements/{j['id']}/mapping", json=j["suggestion"])
    pg.click('nav .tab[data-t="portfolio"]')
    on(pg, "portfolio")
    pg.hover("#pfRows button[data-pid] .amt >> nth=0")
    pg.locator("#tip.on", has_text="From H").wait_for()  # Larchwick NAV is column H ("Ending NAV")
    pg.click("#pfRows button[data-pid] >> nth=0")
    pg.wait_for_selector("#sheet[open].drawer .src-grid tr.on td.mapped")
    assert "Download original" in pg.text_content("#sheetBody")
    assert pg.locator("#sheetBody .src-list .mono", has_text="H").count() == 1
    with pg.expect_download() as dl:
        pg.click("#sheetBody a[download]")
    assert dl.value.suggested_filename.startswith("larchwick_fund_services_2026Q")
    assert pg.evaluate("document.documentElement.scrollHeight <= innerHeight && document.documentElement.scrollWidth <= innerWidth")
    pg.keyboard.press("Escape")
    pg.locator("#sheet").wait_for(state="hidden")

    pg.click('nav .tab[data-t="exceptions"]')
    on(pg, "exceptions")
    pg.locator("#exRows .ex-row", has_text="LP One").locator(".src-btn").click()
    pg.wait_for_selector("#sheet[open] .src-grid td.bad")
    assert pg.locator("#sheetBody .src-grid td.bad", has_text="n/a").count() == 1
    assert pg.locator("#sheetBody b", has_text="<b>Fund</b> Q").count() == 0  # escaped: shown as text, never markup
    assert "<b>Fund</b> Q" in pg.text_content("#sheetBody .src-grid")
    pg.click("#sheetClose")

    pricing(pg)
    pg.locator("#prFall", has_text="14,875,000.50").wait_for()
    pg.click("#prSrc")
    pg.locator("#sheetBody .kv", has_text="Row").wait_for()
    assert "larchwick_fund_services_2026Q2.csv" in pg.text_content("#sheetBody")
    assert [e for e in pg.errors if "status of 422" not in e] == []


def test_pdf_upload_mapping_and_source_page(page):
    """WO-9: a statement PDF goes through the upload control, its labels show on Mapping with their values, and the
    Source panel shows the page image with the value's box, moving it when another field is picked."""
    pg = page
    pg.goto(pg.base + "/")
    sign_in(pg)
    on(pg, "upload")
    assert pg.get_attribute("#upForm [name=file]", "accept") == ".csv,.xlsx,.pdf"
    pg.fill("#upForm [name=administrator]", "Harrowgate Partners")
    pg.set_input_files("#upForm [name=file]", str(SAMPLE / "harrowgate_partners_2026Q2_statement.pdf"))
    pg.click("#upForm button")
    on(pg, "mapping")
    row = pg.locator(".map-row", has_text="Ending Capital Balance")
    assert "USD 14,625,000.00" in row.text_content()
    assert pg.evaluate("document.documentElement.scrollHeight <= innerHeight && document.documentElement.scrollWidth <= innerWidth")
    pg.focus("#mapGo")  # hold to confirm
    pg.keyboard.down(" ")
    pg.wait_for_timeout(1300)
    pg.keyboard.up(" ")
    pg.locator(".toast.ok", has_text="Saved and loaded").last.wait_for()
    pg.click('nav .tab[data-t="portfolio"]')
    on(pg, "portfolio")
    pg.click("#pfRows button[data-pid] >> nth=0")
    pg.wait_for_selector("#sheet[open].drawer .src-page img")
    pg.wait_for_function("() => document.querySelector('#srcImg').complete && document.querySelector('#srcImg').naturalWidth > 0")
    assert pg.text_content("#srcAt") == "Page 1, line 16"
    assert pg.locator("#sheetBody .src-grid").count() == 0
    box = lambda: pg.evaluate("(() => { const b = srcBox.getBoundingClientRect(), i = srcImg.getBoundingClientRect();"
                              " return [b.width, b.height, b.left - i.left, b.top - i.top, i.width]; })()")
    w, h, x, y, iw = box()
    assert 0 < w < iw / 3 and 0 < h < 40 and x > iw / 2  # a small box on the right-aligned figure
    pg.click("#sheetBody .src-list [data-f=fund_name]")
    assert pg.text_content("#srcAt") == "Page 1, line 3"
    pg.wait_for_function(f"() => srcBox.getBoundingClientRect().top - srcImg.getBoundingClientRect().top < {y - 50}")
    assert pg.evaluate("document.documentElement.scrollHeight <= innerHeight && document.documentElement.scrollWidth <= innerWidth")
    pg.keyboard.press("Escape")  # with focus on a field row, Escape still closes the panel
    pg.locator("#sheet").wait_for(state="hidden")
    assert pg.errors == []
