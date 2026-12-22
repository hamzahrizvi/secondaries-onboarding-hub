"""Tab links in a real browser (Edge via Playwright, the one fixed profile folder). Skipped when Playwright or
Edge is not installed (CI), or when another Edge already has the profile open."""
import pytest

from conftest import live_server
from hub.main import create_app

PROFILE = "C:/Users/hrizvi/AppData/Local/Temp/cv-edge-profile"  # never another folder: each one costs ~200 MB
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
    import pathlib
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
    import pathlib
    import httpx
    pg = page
    pg.goto(pg.base + "/")
    sign_in(pg)
    cookies = {c["name"]: c["value"] for c in pg.context.cookies()}
    with httpx.Client(base_url=pg.base, cookies=cookies) as c:
        for q in ("2026Q2", "2026Q3"):
            f = pathlib.Path(__file__).resolve().parent.parent / "samples" / f"larchwick_fund_services_{q}.csv"
            j = c.post("/api/statements", files={"file": (f.name, f.read_bytes())}, data={"administrator": "Larchwick Fund Services"}).json()
            if j["status"] == "needs_mapping":
                j = c.post(f"/api/statements/{j['id']}/mapping", json=j["suggestion"]).json()
            assert j["status"] == "processed", j
    pg.click('nav .tab[data-t="pricing"]')
    on(pg, "pricing")
    pg.select_option("#prInt", label="Quillfield Growth Partners III · Ashwell County Pension Scheme")
    pg.select_option("#prRef", "2026-06-30")
    pg.fill("#prClose", "2026-12-31")
    pg.dispatch_event("#prClose", "change")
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
