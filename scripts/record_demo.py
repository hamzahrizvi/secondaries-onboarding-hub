"""Record a ~2.5 minute walkthrough of the hub to demo/demo.mp4.

    .venv/Scripts/python -m pip install -r requirements-dev.txt
    .venv/Scripts/python scripts/record_demo.py            # headless; add --headed to watch

Starts the hub on a fresh temporary database (dev sign-in), drives Edge through Playwright and converts the
recording with ffmpeg. Uses the installed Edge (channel "msedge"), no browser download, and the ONE fixed
profile folder below: never point it anywhere else, and only one Edge may use it at a time.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import playwright
import uvicorn
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hub.main import create_app  # noqa: E402

PROFILE = os.environ.get("HUB_EDGE_PROFILE") or os.path.join(tempfile.gettempdir(), "cv-edge-profile")
SAMPLES = ROOT / "samples"
FILES = [  # (file, administrator); the last one reuses the first administrator's saved mapping (Q4 drift comes after)
    ("larchwick_fund_services_2026Q2.csv", "Larchwick Fund Services"),
    ("brennwald_fondsverwaltung_2026Q2.csv", "Brennwald Fondsverwaltung"),
    ("saltmarsh_administration_2026Q1.xlsx", "Saltmarsh Administration"),
    ("larchwick_fund_services_2026Q3.csv", "Larchwick Fund Services"),
]


def hold(pg, selector, ms=1300):
    """Press and hold a hold-to-confirm button until its fill runs out."""
    pg.hover(selector)
    pg.mouse.down()
    pg.wait_for_timeout(ms)
    pg.mouse.up()


def use_system_ffmpeg(work: Path) -> None:
    """Playwright records video with its own ffmpeg build (normally `playwright install ffmpeg`, a download).
    If that is missing, hand it the ffmpeg on PATH through a private PLAYWRIGHT_BROWSERS_PATH: a hard link in the
    temp folder, removed with it. Edge itself still comes from the installed channel, not from that folder."""
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return
    browsers = json.loads((Path(playwright.__file__).parent / "driver/package/browsers.json").read_text())["browsers"]
    rev = next(b["revision"] for b in browsers if b["name"] == "ffmpeg")
    if (Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright" / f"ffmpeg-{rev}" / "ffmpeg-win64.exe").exists():
        return
    dst = work / "pw" / f"ffmpeg-{rev}" / "ffmpeg-win64.exe"
    dst.parent.mkdir(parents=True)
    src = os.path.realpath(shutil.which("ffmpeg"))
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(work / "pw")


def start_hub(db_path: str, port: int):
    sock = socket.socket()
    sock.bind(("127.0.0.1", port))
    app = create_app(db_path, dev_login=True)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off"))
    th = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    th.start()
    while not server.started:
        time.sleep(0.05)

    def stop():
        server.should_exit = True
        th.join(5)
        app.state.con.close()  # so the temp folder can be deleted on Windows
    return stop


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8031)
    ap.add_argument("--out", default=str(ROOT / "demo" / "demo.mp4"))
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--speed", type=float, default=1.0, help="pause multiplier; 0.1 for a quick check run")
    args = ap.parse_args()
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg is not on PATH")

    work = Path(tempfile.mkdtemp(prefix="hub-demo-"))
    use_system_ffmpeg(work)
    stop_hub = start_hub(str(work / "demo.db"), args.port)
    base = f"http://127.0.0.1:{args.port}"
    pause = lambda s: time.sleep(s * args.speed)
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                PROFILE, channel="msedge", headless=not args.headed, viewport={"width": 1280, "height": 800},
                record_video_dir=str(work / "video"), record_video_size={"width": 1280, "height": 800})
            try:
                ctx.clear_cookies()
                pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                pg.goto(base + "/")
                pg.wait_for_selector("#devForm:not([hidden])")
                pause(3)
                pg.fill("#devForm [name=user]", "ana")
                pg.fill("#devForm [name=tenant]", "Kestrel Ridge Capital")
                pg.select_option("#devForm [name=role]", "analyst")
                pause(1.5)
                pg.click("#devForm button")
                pg.wait_for_selector("section#t-upload.on")
                pause(3)

                for i, (name, admin) in enumerate(FILES):
                    pg.fill("#upForm [name=administrator]", admin)
                    pg.set_input_files("#upForm [name=file]", str(SAMPLES / name))
                    pause(2)
                    pg.click("#upForm button")
                    if i < 3:  # new layout: check the suggested mapping, then confirm
                        pg.wait_for_selector("section#t-mapping.on #mapRows select")
                        pause(4)
                        pg.locator("#mapRows").evaluate("el => el.closest('.scroll').scrollTo({top: 400, behavior: 'smooth'})")
                        pause(3)
                        hold(pg, "#mapGo")  # Confirm and load is hold-to-confirm
                        pg.locator(".toast.ok", has_text="Saved and loaded").last.wait_for()
                        pause(3.5)
                        pg.click('nav .tab[data-t="upload"]')
                        pg.wait_for_selector("section#t-upload.on")
                        pause(1.5)
                    else:  # same administrator as before: loads straight away
                        pg.locator(".toast.ok", has_text="saved mapping").last.wait_for()
                        pause(5)

                # Larchwick Q4: the administrator renamed a column and added one, so it stops and says what changed
                pg.fill("#upForm [name=administrator]", "Larchwick Fund Services")
                pg.set_input_files("#upForm [name=file]", str(SAMPLES / "larchwick_fund_services_2026Q4.csv"))
                pause(2)
                pg.click("#upForm button")
                pg.locator("#mapDrift", has_text="Columns changed").wait_for()
                pause(3)
                pg.hover("#mapDrift .pill >> nth=1")  # hover lists the renamed column
                pause(3)
                pg.locator(".map-row", has_text="Closing NAV").scroll_into_view_if_needed()
                pause(3)
                hold(pg, "#mapGo")
                pg.locator(".toast.ok", has_text="Saved and loaded").last.wait_for()
                pause(3)

                # Harrowgate sends PDF statements: each label/value line becomes a column with its value as the sample
                pg.click('nav .tab[data-t="upload"]')
                pg.wait_for_selector("section#t-upload.on")
                pg.fill("#upForm [name=administrator]", "Harrowgate Partners")
                pg.set_input_files("#upForm [name=file]", str(SAMPLES / "harrowgate_partners_2026Q2_statement.pdf"))
                pause(2)
                pg.click("#upForm button")
                pg.wait_for_selector("section#t-mapping.on #mapRows select")
                pause(4)
                hold(pg, "#mapGo")
                pg.locator(".toast.ok", has_text="Saved and loaded").last.wait_for()
                pause(3)

                for tab, wait in (("portfolio", 6), ("exceptions", 4)):
                    pg.click(f'nav .tab[data-t="{tab}"]')
                    pg.wait_for_selector(f"section#t-{tab}.on")
                    pause(wait)
                    if tab == "portfolio":  # drill to source: the cell each figure came from, and the rows around it
                        pg.hover("#pfRows button[data-pid] .amt >> nth=0")
                        pause(2.5)
                        pg.click("#pfRows button[data-pid] >> nth=0")
                        pg.wait_for_selector("#sheet[open] .src-grid tr.on")
                        pause(3)
                        pg.locator("#sheetBody .src-grid").evaluate("el => el.scrollTo({left: 400, behavior: 'smooth'})")
                        pause(3)
                        pg.keyboard.press("Escape")
                        pause(1.5)
                        # a figure from the PDF: the page itself, the value boxed; picking a field moves the box
                        pg.locator("#sheet").wait_for(state="hidden")
                        pg.locator("#pfRows button[data-pid]", has_text="Harrowgate").first.click()
                        pg.wait_for_selector("#sheet[open] .src-page img")
                        pause(3.5)
                        pg.click("#sheetBody .src-list [data-f=fund_name]")
                        pause(2.5)
                        pg.click("#sheetBody .src-list [data-f=nav]")
                        pause(2.5)
                        pg.keyboard.press("Escape")
                        pg.locator("#sheet").wait_for(state="hidden")
                        pause(1.5)
                pg.locator("#exRows input").first.fill("Administrator confirmed the NAV; corrected file to follow")
                pause(2)
                pg.locator("#exRows button[data-id]").first.click()
                pg.locator(".toast.ok", has_text="Resolved").last.wait_for()
                pause(3)
                pg.click('#exStatus [data-s="resolved"]')
                pause(3.5)

                # Pricing: an interest with Q2 and Q3 loaded, priced off the Q2 NAV and rolled forward with the Q3 flows
                pg.click('nav .tab[data-t="pricing"]')
                pg.wait_for_selector("section#t-pricing.on")
                pg.click("#prPick")
                pause(1.5)
                pg.click("#sheet button[data-k]:has-text('Quillfield Growth Partners III'):has-text('Ashwell County Pension Scheme')")
                pg.fill("#prRef", "2026-06-30")
                pg.dispatch_event("#prRef", "change")
                pg.locator("#prFall", has_text="14,875,000.50").wait_for()  # the waterfall counts up to the adjusted NAV
                pause(5)
                pg.click("#bidForm [name=bidder]")
                pg.keyboard.type("Harbour Lane Secondaries", delay=40 * args.speed)
                pg.click("#bidForm [name=pct]")
                pg.keyboard.type("92.5", delay=180 * args.speed)  # readouts update with every key
                pause(4)
                pg.click("#bidForm button[type=submit]")
                pg.locator(".toast.ok", has_text="Bid saved").last.wait_for()
                pause(4)

                pg.click('nav .tab[data-t="audit"]')
                pg.wait_for_selector("#auChain .pill.ok")
                pause(6)

                pg.goto(base + "/docs")  # API docs exist only with dev sign-in, which this demo uses
                pg.wait_for_selector("text=Secondaries Onboarding Hub", timeout=30000)
                pause(4)
                pg.mouse.wheel(0, 1200)
                pause(5)
                video = pg.video
            finally:
                ctx.close()  # closes Edge and finishes the video file
            webm = video.path()
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(webm), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", str(out)], check=True)
        print(f"wrote {out}")
    finally:
        stop_hub()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
