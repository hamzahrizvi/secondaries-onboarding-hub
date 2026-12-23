"""Secondaries Onboarding Hub: map administrator statements to one schema, check them, serve clean positions."""
from __future__ import annotations

import functools
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import sqlite3
import sys
import statistics
import threading
import time
import uuid
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote, urlparse

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from openpyxl.utils import get_column_letter
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StrictFloat, StrictInt, StrictStr, StringConstraints
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from . import audit, ingest, pdfwork, pricing
from .oidc import OIDC

log = logging.getLogger("hub")
MAX_BYTES = 5 * 1024 * 1024
MAX_UNZIPPED = 5 * 1024 * 1024  # a capital account statement is a few hundred rows; an .xlsx is a zip: the sum of its members' declared sizes
MAX_WEBHOOKS = 5
MAX_IN_FLIGHT = 5  # webhook sends queued or running per tenant; more are skipped and audited
WEBHOOK_DEADLINE = 5.0  # seconds of wall clock per send, headers included
IDLE_SECONDS = 30 * 60
MAX_SESSION_SECONDS = 8 * 3600
# ponytail: one pool for every tenant. With 5 in flight each, three slow tenants at once fill 15 of 16 workers;
# a fourth tenant's hooks would then wait up to WEBHOOK_DEADLINE. Raise max_workers if that gets real.
_webhook_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="webhook")
STATIC = Path(__file__).parent / "static"
ROOT = Path(__file__).resolve().parent.parent
RID_OK = re.compile(r"[A-Za-z0-9._:-]{8,64}")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
# /docs loads Swagger UI from jsDelivr and runs one inline script
DOCS_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
HEADERS = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
           "Permissions-Policy": "camera=(), microphone=(), geolocation=()"}
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]

SCHEMA = """
CREATE TABLE IF NOT EXISTS statements (
  id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, administrator TEXT NOT NULL, filename TEXT NOT NULL,
  sha256 TEXT NOT NULL, content BLOB NOT NULL, status TEXT NOT NULL, positions INTEGER NOT NULL DEFAULT 0,
  exceptions INTEGER NOT NULL DEFAULT 0, uploaded_by TEXT NOT NULL, uploaded_at TEXT NOT NULL,
  headers_json TEXT NOT NULL, sample_json TEXT NOT NULL, suggestion_json TEXT, UNIQUE (tenant, sha256));
CREATE TABLE IF NOT EXISTS mappings (
  tenant TEXT NOT NULL, admin_key TEXT NOT NULL, mapping_json TEXT NOT NULL, date_format TEXT NOT NULL,
  decimal TEXT NOT NULL, saved_by TEXT NOT NULL, saved_at TEXT NOT NULL, PRIMARY KEY (tenant, admin_key));
CREATE TABLE IF NOT EXISTS positions (
  id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, statement_id INTEGER NOT NULL, fund_name TEXT NOT NULL,
  lp_name TEXT NOT NULL, as_of_date TEXT NOT NULL, currency TEXT NOT NULL, commitment TEXT, contributions TEXT,
  distributions TEXT, nav TEXT, unfunded TEXT, opening_nav TEXT, period_contributions TEXT,
  period_distributions TEXT, period_gains TEXT, recallable_distributions TEXT);
CREATE INDEX IF NOT EXISTS positions_tenant ON positions (tenant, fund_name, lp_name, as_of_date);
CREATE TABLE IF NOT EXISTS exceptions (
  id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, statement_id INTEGER NOT NULL, row_number INTEGER NOT NULL,
  problems_json TEXT NOT NULL, raw_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
  resolution_note TEXT, resolved_by TEXT, resolved_at TEXT);
CREATE TABLE IF NOT EXISTS webhooks (
  id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, url TEXT NOT NULL, secret TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, tenant TEXT NOT NULL, actor TEXT NOT NULL,
  type TEXT NOT NULL, payload_json TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL, request_id TEXT);
CREATE TABLE IF NOT EXISTS settings (
  tenant TEXT PRIMARY KEY, intake_paused INTEGER NOT NULL DEFAULT 0, two_person_mapping INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS cashflows (
  id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, fund_name TEXT NOT NULL, lp_name TEXT NOT NULL, date TEXT NOT NULL,
  type TEXT NOT NULL, amount TEXT NOT NULL, note TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bids (
  id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, fund_name TEXT NOT NULL, lp_name TEXT NOT NULL,
  body_json TEXT NOT NULL, implied TEXT, created_at TEXT NOT NULL);
-- the audit log is append-only in the database itself: editing it takes a schema change first (WO-7)
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, 'The audit log is append-only.'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, 'The audit log is append-only.'); END;
-- INSERT OR REPLACE deletes the old row without firing DELETE triggers: refuse an insert onto an existing id
CREATE TRIGGER IF NOT EXISTS audit_no_replace BEFORE INSERT ON audit WHEN EXISTS (SELECT 1 FROM audit WHERE id = NEW.id)
  BEGIN SELECT RAISE(ABORT, 'The audit log is append-only.'); END;
CREATE TABLE IF NOT EXISTS page_images (
  statement_id INTEGER NOT NULL, page INTEGER NOT NULL, png BLOB NOT NULL, PRIMARY KEY (statement_id, page));
CREATE TABLE IF NOT EXISTS held_hooks (
  id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, actor TEXT NOT NULL, statement_id INTEGER NOT NULL,
  body BLOB NOT NULL, request_id TEXT, webhook_id INTEGER);
"""
# Columns added after WO-1: added to an older database on start.
MIGRATIONS = ["ALTER TABLE statements ADD COLUMN pdf_grid_json TEXT",  # WO-9: a PDF is parsed once, in a child
              "ALTER TABLE audit ADD COLUMN request_id TEXT", "ALTER TABLE statements ADD COLUMN pending_json TEXT",
              "ALTER TABLE statements ADD COLUMN pending_by TEXT", "ALTER TABLE statements ADD COLUMN pending_by_id TEXT",
              "ALTER TABLE held_hooks ADD COLUMN webhook_id INTEGER",
              # WO-7: every header a mapping was confirmed with (unused ones too), and a waiting file's column drift
              "ALTER TABLE mappings ADD COLUMN headers_json TEXT", "ALTER TABLE statements ADD COLUMN drift_json TEXT",
              # WO-8: where each loaded row came from, and the mapping a statement was processed with
              "ALTER TABLE positions ADD COLUMN source_row INTEGER", "ALTER TABLE exceptions ADD COLUMN source_row INTEGER",
              "ALTER TABLE statements ADD COLUMN processed_json TEXT"]


def read_env(path: Path) -> dict:
    """KEY=value lines of a .env file (no values are logged). Missing file: empty."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    out = {}
    for line in lines:
        k, sep, v = line.strip().partition("=")
        k = k.removeprefix("export ").strip()
        if sep and k and not k.startswith("#"):
            out[k] = v.strip().strip('"').strip("'")
    return out


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def origin(url: str) -> str:
    """scheme://host only: what goes in logs and the audit trail (paths and queries can carry tokens)."""
    p = urlparse(url)
    return f"{p.scheme}://{p.hostname}"


def host_is_global(host: str | None) -> bool | None:
    """True if every address the host resolves to is public, False if any is not, None if it does not resolve."""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError, ValueError):
        return None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global:
            return False
    return bool(infos)


def make_sender(allow_private: bool):
    def send_webhook(url: str, body: bytes, headers: dict) -> bool:
        """POST and wait for the status line and headers only, never the body. A timer shuts the socket once
        WEBHOOK_DEADLINE has passed, so a receiver that dribbles its headers a byte at a time is cut off too."""
        # ponytail: httpx resolves the host again on connect, so DNS rebinding between check and connect is possible;
        # pin the checked IP in a custom transport if that matters
        if not allow_private and host_is_global(urlparse(url).hostname) is not True:
            log.warning("webhook to %s refused: host is not a public address", origin(url))
            return False
        socks, over = [], threading.Event()

        def cut(s):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        def trace(event, info):
            if event == "connection.connect_tcp.complete":
                socks.append(s := info["return_value"].get_extra_info("socket"))
                if over.is_set():
                    cut(s)

        def expire():
            over.set()
            for s in socks:
                cut(s)

        timer = threading.Timer(WEBHOOK_DEADLINE, expire)
        timer.daemon = True
        timer.start()
        try:
            with httpx.Client(timeout=WEBHOOK_DEADLINE, follow_redirects=False) as c, \
                    c.stream("POST", url, content=body, headers=headers, extensions={"trace": trace}) as r:
                r.raise_for_status()
            return not over.is_set()
        except (httpx.HTTPError, OSError) as e:
            log.warning("webhook to %s failed: %s", origin(url), "deadline" if over.is_set() else type(e).__name__)
            return False
        finally:
            timer.cancel()
    return send_webhook


class DevLogin(BaseModel):
    user: Name
    tenant: Name
    role: Literal["admin", "analyst", "read_only"]


class MappingIn(BaseModel):
    mapping: dict[str, str | None]
    date_format: Annotated[str, StringConstraints(min_length=2, max_length=40)]
    decimal: Literal[".", ","]


class ResolveIn(BaseModel):
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class WebhookIn(BaseModel):
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)]


class NoteIn(BaseModel):
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""


Amount = StrictStr | StrictInt | StrictFloat  # money and percentages may arrive as JSON strings or numbers


class CashflowIn(BaseModel):
    fund_name: Name
    lp_name: Name
    date: str
    type: str
    amount: Amount
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""


class BidIn(BaseModel):
    fund_name: Name
    lp_name: Name
    reference_date: str
    close_date: str | None = None
    bidder: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
    pct_of_nav: Amount


class SettingsIn(BaseModel):
    intake_paused: bool | None = None
    two_person_mapping: bool | None = None


# ---- request dependencies ----

@contextmanager
def tx(app):
    with app.state.lock:  # ponytail: one lock for the whole app; fine for a few users, move to Postgres for more
        try:
            yield app.state.con
        except BaseException:
            app.state.con.rollback()
            raise


def _db(request: Request):
    with tx(request.app) as con:
        yield con


DB = Depends(_db, scope="function")  # lock released as soon as the handler returns, before background tasks


def who(request: Request) -> dict:
    """The signed-in user. Signs out after IDLE_SECONDS without a request, or MAX_SESSION_SECONDS after sign-in.
    Handlers list this (or writer/admin) before DB: it may take the lock itself to audit the sign-out."""
    s = request.session
    u = s.get("who")
    if not u or not s.get("uid"):  # a session from before account ids: sign in again
        raise HTTPException(401, "Not signed in.")
    t = time.time()
    why = "idle" if t - s.get("seen", t) > IDLE_SECONDS else "max_age" if t - s.get("t0", t) > MAX_SESSION_SECONDS else None
    if why:
        s.clear()
        with tx(request.app) as con:
            audit.log(con, u["tenant"], actor(u), "signed_out", {"reason": why})
        raise HTTPException(401, "Signed out after 30 minutes without activity." if why == "idle"
                            else "Signed out: sessions last 8 hours.")
    s["seen"] = int(t)
    return u | {"uid": s["uid"]}


def sign_in(request: Request, u: dict, uid: str) -> None:
    """uid is the stable account id (OIDC issuer and sub; dev login the name trimmed and casefolded). Approvals
    compare it, never the display name."""
    request.session["who"] = u
    request.session["uid"] = uid
    request.session["t0"] = request.session["seen"] = int(time.time())


def writer(u: dict = Depends(who)) -> dict:
    if u["role"] not in ("admin", "analyst"):
        raise HTTPException(403, "Your role cannot change data.")
    return u


def admin(u: dict = Depends(who)) -> dict:
    if u["role"] != "admin":
        raise HTTPException(403, "Only an admin can manage webhooks.")
    return u


def boss(u: dict = Depends(who)) -> dict:
    if u["role"] != "admin":
        raise HTTPException(403, "Only an admin can do this.")
    return u


def owned(con, table: str, oid: str, tenant: str):
    """Row of this tenant, else 404 (another tenant's row looks exactly like a missing one)."""
    row = con.execute(f"SELECT * FROM {table} WHERE id = ? AND tenant = ?", (oid, tenant)).fetchone()
    if row is None:
        raise HTTPException(404, "Not found.")
    return row


def actor(u: dict) -> str:
    return f"user:{u['user']}"


# ---- views ----

def statement_view(r) -> dict:
    out = {k: r[k] for k in ("id", "administrator", "filename", "status", "positions", "exceptions",
                             "uploaded_by", "uploaded_at", "sha256")}
    if r["status"] in ("needs_mapping", "awaiting_approval"):
        out |= {"headers": json.loads(r["headers_json"]), "sample_rows": json.loads(r["sample_json"]),
                "suggestion": json.loads(r["suggestion_json"] or "null")}
    out["drift"] = json.loads(r["drift_json"] or "null") if r["status"] in ("needs_mapping", "awaiting_approval") else None
    if r["status"] == "awaiting_approval":
        out["pending"] = json.loads(r["pending_json"]) | {"submitted_by": r["pending_by"], "submitted_by_id": r["pending_by_id"]}
    return out


# ---- pricing (WO-4): one fund interest is a fund and an LP, matched ignoring case and extra spaces ----

def ikey(s: str) -> str:
    return " ".join(str(s).split()).casefold()


def day(v, what: str) -> date:
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError
        return date.fromisoformat(v)
    except (TypeError, ValueError):
        raise HTTPException(422, f"The {what} must be a date written as YYYY-MM-DD.") from None


def number(v, what: str) -> Decimal:
    try:
        d = Decimal(str(v)) if not isinstance(v, bool) else None
    except InvalidOperation:
        d = None
    if d is None or not d.is_finite():
        raise HTTPException(422, f"The {what} must be a number.")
    return Decimal(format(d, "f"))  # 1E+2 -> 100, so echoed values read normally


def interest_positions(con, tenant: str, fund: str, lp: str) -> list[dict]:
    """The interest's positions (rows that passed the rules), money as Decimal, as_of_date as a date."""
    # ponytail: filters a tenant's positions in Python; add normalised key columns and an index if that grows large
    out = []
    for r in con.execute("SELECT * FROM positions WHERE tenant = ? ORDER BY id", (tenant,)):
        if ikey(r["fund_name"]) == ikey(fund) and ikey(r["lp_name"]) == ikey(lp):
            out.append({k: r[k] for k in ("id", "statement_id", "fund_name", "lp_name", "currency")}
                       | {"as_of_date": date.fromisoformat(r["as_of_date"])}
                       | {f: Decimal(r[f]) for f in ingest.MONEY})
    return out


def interest_flows(con, tenant: str, fund: str | None, lp: str | None) -> list[dict]:
    """Manual notices as stored: the amount is the exact value sent, rounded only in output (pricing._money)."""
    rows = con.execute("SELECT * FROM cashflows WHERE tenant = ? ORDER BY date, id", (tenant,))
    return [{k: r[k] for k in ("id", "fund_name", "lp_name", "date", "type", "amount", "note", "created_by", "created_at")}
            for r in rows if (fund is None or ikey(r["fund_name"]) == ikey(fund)) and (lp is None or ikey(r["lp_name"]) == ikey(lp))]


def shown(flow: dict) -> dict:
    return flow | {"amount": pricing._money(Decimal(flow["amount"]))}


def roll(con, tenant: str, fund, lp, reference_date, close_date) -> dict:
    """The roll-forward for an interest, with the contract's 404 and 422 answers."""
    if not (fund or "").strip() or not (lp or "").strip() or not reference_date:
        raise HTTPException(422, "Pick a fund, an LP and a reference date.")
    r = day(reference_date, "reference date")
    c = day(close_date, "closing date") if close_date else datetime.now(UTC).date()
    if c < r:
        raise HTTPException(422, "The closing date is before the reference date.")
    held = interest_positions(con, tenant, fund, lp)
    try:
        out = pricing.roll_forward(held, interest_flows(con, tenant, fund, lp), r, c)
        # the same position roll_forward priced from (on one date the later row wins)
        return out | {"reference_position_id": next((p["id"] for p in reversed(held) if p["as_of_date"] == r), None)}
    except LookupError:
        held = sorted({p["as_of_date"].isoformat() for p in held}, reverse=True)
        raise HTTPException(404, f"No loaded position for this fund and LP on {r.isoformat()}."
                            + (f" Loaded: {', '.join(held)}." if held else "")) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


def settings_of(con, tenant: str) -> dict:
    r = con.execute("SELECT intake_paused, two_person_mapping FROM settings WHERE tenant = ?", (tenant,)).fetchone()
    return {"intake_paused": bool(r and r[0]), "two_person_mapping": bool(r and r[1])}


def audit_entries(con, tenant: str) -> list[dict]:
    return [{"id": r["id"], "ts": r["ts"], "actor": r["actor"], "type": r["type"], "event": r["type"],
             "payload": json.loads(r["payload_json"]), "request_id": r["request_id"], "prev_hash": r["prev_hash"],
             "hash": r["hash"]} for r in con.execute("SELECT * FROM audit WHERE tenant = ? ORDER BY id", (tenant,))]


def position_view(r) -> dict:
    out = {k: r[k] for k in ("id", "statement_id", "fund_name", "lp_name", "as_of_date", "currency")}
    return out | {f: ingest.money_str(r[f]) for f in ingest.MONEY} | {"source_row": r["source_row"]}


def exception_view(r) -> dict:
    problems = sorted(json.loads(r["problems_json"]), key=lambda p: p[0])
    return {"id": r["id"], "statement_id": r["statement_id"], "row_number": r["row_number"],
            "rules": sorted({c for c, _ in problems}), "reasons": [m for _, m in problems],
            "reasons_by_rule": {c: " ".join(m for cc, m in problems if cc == c) for c, _ in problems},
            "raw": json.loads(r["raw_json"]), "status": r["status"], "resolution_note": r["resolution_note"],
            "resolved_by": r["resolved_by"], "resolved_at": r["resolved_at"], "source_row": r["source_row"]}


def source_view(st, g: dict, src: int, values: dict) -> dict:
    """WO-8: where a loaded row's figures came from. values: the canonical value per field (None: failed to parse)."""
    used, named = json.loads(st["processed_json"]), dict(g["columns"])
    index = {h: i for i, h in named.items()}
    cols = [(i, named.get(i, "")) for i in range(max(named) + 1)]  # blank-header columns too, so letters line up
    k = next((j for j, (s, _) in enumerate(g["rows"]) if s == src), None)
    if k is None:
        raise HTTPException(404, "Source row not found in the stored file.")
    cell = lambda r, i: ingest.text(r[i]) if i < len(r) else ""
    row, letter = g["rows"][k][1], get_column_letter
    by_field = {t: h for h, t in used["mapping"].items() if t and h in index}
    pdf, where = g.get("kind"), g.get("where", {}).get(src, {})  # WO-9: a PDF's cells are page positions
    fields, sheet = {}, g["sheet"]
    for f in ingest.FIELDS:  # schema order; only the fields this statement mapped
        if f in by_field:
            h, i = by_field[f], index[by_field[f]]
            raw = cell(row, i)
            fields[f] = {"cell": f"{letter(i + 1)}{src}", "column": letter(i + 1), "header": h, "raw": raw,
                         "value": values.get(f) if raw != "" else None}
            if pdf:
                page, ref, box = where.get(i, (None, None, None))
                fields[f] |= {"cell": ref, "page": page, "bbox": box} | ({"column": None} if pdf == "statement" else {})
    if pdf:
        pages = [p for p, _, _ in where.values()]
        sheet = f"Page {next((x['page'] for x in fields.values() if x['page']), pages[0] if pages else 1)}"
    ctx = [(s, r) for s, r in g["rows"][max(0, k - 2):k + 3]] if pdf != "statement" else [(src, row)]
    out = {"statement_id": st["id"], "filename": st["filename"], "administrator": st["administrator"], "sheet": sheet,
           "source_row": src, "fields": fields,
           "context": {"columns": [{"column": None if pdf == "statement" else letter(i + 1), "header": h} for i, h in cols],
                       "rows": [{"source_row": s, "cells": [cell(r, i) or None for i, _ in cols]} for s, r in ctx]}}
    if pdf:  # the Source panel scales each value's box onto the page image
        out["page_sizes"] = {str(p): g["page_sizes"][p] for p in sorted({x["page"] for x in fields.values() if x["page"]})}
    return out


# ---- core ----

def mapping_problem(mapping: dict, headers: list[str], date_format: str) -> str | None:
    unknown_cols = [h for h in mapping if h not in headers]
    targets = [t for t in mapping.values() if t is not None]
    if unknown_cols:
        return f"Column(s) not in the file: {', '.join(unknown_cols)}."
    if bad := sorted({t for t in targets if t not in ingest.FIELDS}):
        return f"Unknown target field(s): {', '.join(bad)}."
    if twice := sorted({t for t in targets if targets.count(t) > 1}):
        return f"Target field(s) used more than once: {', '.join(twice)}."
    if missing := [f for f in ingest.REQUIRED if f not in targets]:
        return f"Required field(s) not mapped: {', '.join(missing)}."
    if not ingest.date_format_ok(date_format):
        return f"date_format '{date_format}' is not a valid strptime format."
    return None


def check(rows: list, mapping: dict, date_format: str, dec: str) -> list:
    """Row checks need no database, so they run before the app lock is taken: [(row, cells, values, problems)]."""
    return [(n, cells, *ingest.check_row(cells, mapping, date_format, dec), src) for n, cells, src in rows]


def stored_grid(st) -> dict:
    """The statement's grid: a PDF's as stored at upload (never opened again in this process), else the file read
    again. Call it outside the app lock."""
    if st["pdf_grid_json"]:
        return ingest.grid_load(st["pdf_grid_json"])
    if st["filename"].lower().endswith(".pdf"):  # only a PDF stored before grids were kept
        raise HTTPException(409, "Upload this PDF again to read it.")
    return ingest.grid(st["content"], st["filename"])


def stored_rows(st) -> list:
    """The statement's rows (see stored_grid)."""
    return ingest.table(stored_grid(st))[1]


def process(con, st, checked: list, used: dict) -> tuple[int, int]:
    """Under the lock: the duplicate rule against loaded positions, then the inserts. Returns (positions, exceptions).
    used: the {"mapping", "date_format", "decimal"} the rows were read with, kept on the statement (WO-8)."""
    key = lambda f, l, d: (" ".join(f.split()).casefold(), " ".join(l.split()).casefold(), d)
    loaded = {key(r["fund_name"], r["lp_name"], r["as_of_date"]): r["statement_id"]
              for r in con.execute("SELECT fund_name, lp_name, as_of_date, statement_id FROM positions WHERE tenant = ?", (st["tenant"],))}
    seen, pos, exc = set(), [], []
    cols = ["fund_name", "lp_name", "as_of_date", "currency", *ingest.MONEY]
    for n, cells, v, problems, src in checked:
        if all(f in v for f in ("fund_name", "lp_name", "as_of_date")):
            k = key(v["fund_name"], v["lp_name"], v["as_of_date"].isoformat())
            if k in seen or k in loaded:
                problems.append(("R5_duplicate", "Same fund, LP and date already appear earlier in this file." if k in seen
                                 else f"Same fund, LP and date are already loaded from file {loaded[k]}."))
            seen.add(k)
        if problems:
            exc.append((st["tenant"], st["id"], n, json.dumps(problems), json.dumps({h: ingest.text(c) for h, c in cells.items()}), src))
        else:
            pos.append((st["tenant"], st["id"], src, *[v[c].isoformat() if c == "as_of_date" else str(v[c]) for c in cols]))
    con.executemany("INSERT INTO exceptions (tenant, statement_id, row_number, problems_json, raw_json, source_row) VALUES (?,?,?,?,?,?)", exc)
    con.executemany(f"INSERT INTO positions (tenant, statement_id, source_row, {', '.join(cols)}) VALUES (?,?,?{',?' * len(cols)})", pos)
    npos, nexc = len(pos), len(exc)
    con.execute("UPDATE statements SET status = 'processed', positions = ?, exceptions = ?, processed_json = ? WHERE id = ?",
                (npos, nexc, json.dumps(used), st["id"]))
    return npos, nexc


def _send(app, tenant: str, who_: str, statement_id: int, body: bytes, wid: int, url: str, secret: str, rid) -> None:
    """Runs on the webhook pool, never on a request thread: send, then audit the result under the lock."""
    try:
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        try:
            ok = app.state.webhook_sender(url, body, {"Content-Type": "application/json", "X-Hub-Signature-256": sig}) is not False
        except Exception as e:
            log.warning("webhook to %s failed: %s", origin(url), type(e).__name__)
            ok = False
        with tx(app) as con:
            audit.log(con, tenant, who_, "webhook_sent" if ok else "webhook_failed",
                      {"webhook_id": wid, "url": origin(url), "statement_id": statement_id}, rid)
    finally:
        with tx(app) as con:  # free this slot and hand it straight to a held event, if one is waiting
            send_held(app, con, tenant, freed=1)


def _submit(app, tenant: str, who_: str, statement_id: int, body: bytes, wid: int, url: str, secret: str, rid) -> None:
    fut = _webhook_pool.submit(_send, app, tenant, who_, statement_id, body, wid, url, secret, rid)
    app.state.futures.add(fut)
    fut.add_done_callback(app.state.futures.discard)


def send_held(app, con, tenant: str, freed: int = 0) -> None:
    """Frees `freed` send slots, then fills the free slots with held events, oldest first (lock held). A held event
    is never skipped for the cap: it waits for room. One whose webhook was deleted goes with it."""
    try:
        held = [] if settings_of(con, tenant)["intake_paused"] else con.execute(
            "SELECT h.*, w.url, w.secret FROM held_hooks h JOIN webhooks w ON w.id = h.webhook_id AND w.tenant = h.tenant "
            "WHERE h.tenant = ? ORDER BY h.id", (tenant,)).fetchall()
    except sqlite3.Error:  # database closed at shutdown: still free the slot
        held = []
    with app.state.hooks_cv:  # free and refill in one step, so wait_webhooks never sees a gap
        busy = app.state.in_flight.get(tenant, 0) - freed
        go = held[:max(0, MAX_IN_FLIGHT - busy)]
        app.state.in_flight[tenant] = busy + len(go)
        app.state.hooks_cv.notify_all()
    for h in go:
        con.execute("DELETE FROM held_hooks WHERE id = ?", (h["id"],))
        _submit(app, tenant, h["actor"], h["statement_id"], h["body"], h["webhook_id"], h["url"], h["secret"], h["request_id"])
    if go:
        con.commit()


def deliver(app, con, tenant: str, who_: str, statement_id: int, body: bytes, rid=None) -> None:
    """Hands each of the tenant's webhooks to the pool and returns at once. Called with the lock held (con)."""
    for w in con.execute("SELECT * FROM webhooks WHERE tenant = ? ORDER BY id", (tenant,)).fetchall():
        with app.state.hooks_cv:
            busy = app.state.in_flight.get(tenant, 0)
            if busy < MAX_IN_FLIGHT:
                app.state.in_flight[tenant] = busy + 1
        if busy >= MAX_IN_FLIGHT:
            audit.log(con, tenant, who_, "webhook_skipped", {"webhook_id": w["id"], "url": origin(w["url"]),
                      "statement_id": statement_id, "reason": f"{MAX_IN_FLIGHT} sends already in flight"}, rid)
            continue
        _submit(app, tenant, who_, statement_id, body, w["id"], w["url"], w["secret"], rid)


def wait_webhooks(app, timeout: float = 10) -> bool:
    """Block until no webhook send of this app is queued or running (tests and shutdown)."""
    with app.state.hooks_cv:
        return app.state.hooks_cv.wait_for(lambda: not any(app.state.in_flight.values()), timeout)


def announce(request: Request, con, u: dict, sid: int, event: dict) -> None:
    """Posts an event to each of the tenant's webhooks (lock held): held while intake is paused, capped as usual."""
    body = json.dumps(event, separators=(",", ":")).encode()
    hooks = [w["id"] for w in con.execute("SELECT id FROM webhooks WHERE tenant = ? ORDER BY id", (u["tenant"],))]
    if hooks:
        if settings_of(con, u["tenant"])["intake_paused"]:  # held until intake resumes, for the hooks there now
            con.executemany("INSERT INTO held_hooks (tenant, actor, statement_id, body, request_id, webhook_id) VALUES (?,?,?,?,?,?)",
                            [(u["tenant"], actor(u), sid, body, audit.request_id.get(), w) for w in hooks])
            audit.log(con, u["tenant"], actor(u), "webhook_held", {"statement_id": sid, "webhook_ids": hooks})
        else:
            deliver(request.app, con, u["tenant"], actor(u), sid, body, audit.request_id.get())


def processed(request: Request, con, u: dict, st, checked: list, how: str, used: dict) -> dict:
    npos, nexc = process(con, st, checked, used)
    audit.log(con, u["tenant"], actor(u), "statement_processed",
              {"statement_id": st["id"], "positions": npos, "exceptions": nexc, "mapping": how})
    announce(request, con, u, st["id"], {"event": "statement.processed", "statement_id": st["id"], "tenant": u["tenant"],
                                         "positions": npos, "exceptions": nexc})
    return {"id": st["id"], "status": "processed", "positions": npos, "exceptions": nexc, "duplicate_file": False}


DRIFT_NAMES = 50


def short(drift: dict) -> dict:
    """Drift with each list cut to DRIFT_NAMES; when anything was cut, "truncated": true and the full "counts"."""
    lists = ("added", "removed", "renamed")
    out = drift | {k: drift[k][:DRIFT_NAMES] for k in lists}
    if any(len(drift[k]) > DRIFT_NAMES for k in lists):
        out |= {"truncated": True, "counts": {k: len(drift[k]) for k in lists}}
    return out


def drift_by_administrator(con, tenant: str) -> list[dict]:
    """Column-drift alerts per administrator, from the audit log: most first."""
    by = {}
    for r in con.execute("SELECT ts, payload_json FROM audit WHERE tenant = ? AND type = 'column_drift' ORDER BY id", (tenant,)):
        name = json.loads(r["payload_json"])["administrator"]
        d = by.setdefault(name.casefold(), {"count": 0})
        d |= {"administrator": name, "count": d["count"] + 1, "last_at": r["ts"]}
    return sorted(by.values(), key=lambda d: (-d["count"], d["administrator"].casefold()))


def saved_headers(saved) -> list[str]:
    """Headers a mapping was confirmed with; a mapping saved before WO-7 has only its mapped columns."""
    return json.loads(saved["headers_json"] or "null") or list(json.loads(saved["mapping_json"]))


def same_headers(a: list[str], b: list[str]) -> bool:
    return {ingest.norm(h) for h in a} == {ingest.norm(h) for h in b}


def save_mapping(con, tenant: str, st, mapping: dict, fmt: str, dec: str, by: str) -> None:
    con.execute("INSERT OR REPLACE INTO mappings (tenant, admin_key, mapping_json, date_format, decimal, saved_by, saved_at, "
                "headers_json) VALUES (?,?,?,?,?,?,?,?)", (tenant, st["administrator"].casefold(), json.dumps(mapping), fmt,
                dec, by, now(), st["headers_json"]))


# ---- app ----

def create_app(db_path: str, dev_login: bool = False, allow_private_webhooks: bool | None = None,
               require_secret: bool = False, env=None) -> FastAPI:
    """allow_private_webhooks (or env HUB_ALLOW_PRIVATE_WEBHOOKS=1) lets webhooks reach loopback/private hosts.
    Off by default; for local testing only. require_secret: refuse to start without HUB_SESSION_SECRET unless
    dev login is on (the served module-level app sets it; otherwise a random per-process key is used).
    env: where settings are read from (default os.environ; the served app adds the repo's .env underneath)."""
    env = os.environ if env is None else env
    # Parsing a file is CPU work on a request thread; with the default 5 ms GIL switch interval another client's GET
    # waited 0.3 s behind it, at 0.5 ms it waits under 10 ms. Process-wide.
    # ponytail: parse in a worker process instead if uploads get large or frequent
    sys.setswitchinterval(0.0005)
    if allow_private_webhooks is None:
        allow_private_webhooks = env.get("HUB_ALLOW_PRIVATE_WEBHOOKS") == "1"
    oidc_env = [env.get(k) for k in ("OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET")]
    if any(oidc_env) and not all(oidc_env):
        raise RuntimeError("Set all of OIDC_ISSUER, OIDC_CLIENT_ID and OIDC_CLIENT_SECRET, or none.")
    if all(oidc_env) and dev_login:
        raise RuntimeError("Dev login and OIDC are both configured; turn one off.")
    sso = OIDC(*oidc_env, env.get("OIDC_TENANT_CLAIM"), env.get("OIDC_REDIRECT_URI")) if all(oidc_env) else None
    session_secret = env.get("HUB_SESSION_SECRET")

    @asynccontextmanager
    async def lifespan(_app):
        # Checked when the server starts, not in create_app: the module-level `app` is built on import (contract).
        if require_secret and not dev_login and not session_secret:
            raise RuntimeError("HUB_SESSION_SECRET is required unless HUB_DEV_LOGIN=1.")
        yield
        for f in list(_app.state.futures):  # sends that never started; running ones end by their deadline
            f.cancel()

    # API docs only with dev login: production serves none, so its CSP never needs the docs exception.
    app = FastAPI(title="Secondaries Onboarding Hub", lifespan=lifespan, docs_url="/docs" if dev_login else None,
                  redoc_url="/redoc" if dev_login else None, openapi_url="/openapi.json" if dev_login else None)
    # Secure cookie always, except with dev login (plain http on localhost) unless HUB_HTTPS_ONLY=1 asks for it.
    app.add_middleware(SessionMiddleware, secret_key=session_secret or secrets.token_hex(32), same_site="lax",
                       https_only=not dev_login or env.get("HUB_HTTPS_ONLY") == "1", max_age=MAX_SESSION_SECONDS)

    @app.middleware("http")
    async def request_id_and_headers(request: Request, call_next):
        # Outermost middleware, added last: runs around the session middleware and every error response.
        rid = request.headers.get("x-request-id", "")
        rid = rid if RID_OK.fullmatch(rid) else uuid.uuid4().hex
        request.state.rid = rid
        token = audit.request_id.set(rid)
        try:
            resp = await call_next(request)
        except Exception:
            log.exception("unhandled error, request %s", rid)
            resp = JSONResponse({"detail": "Something went wrong on our side.", "request_id": rid}, 500)
        finally:
            audit.request_id.reset(token)
        resp.headers["X-Request-ID"] = rid
        resp.headers["Content-Security-Policy"] = DOCS_CSP if dev_login and request.url.path in ("/docs", "/redoc") else CSP
        resp.headers.update(HEADERS)
        return resp

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, e: StarletteHTTPException):
        return JSONResponse({"detail": e.detail, "request_id": getattr(request.state, "rid", None)}, e.status_code,
                            headers=getattr(e, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, e: RequestValidationError):
        # detail is a sentence for people; errors keeps pydantic's list for programs
        errors = jsonable(e.errors())
        return JSONResponse({"detail": plain(errors), "errors": errors, "request_id": getattr(request.state, "rid", None)}, 422)

    con = sqlite3.connect(db_path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    for sql in MIGRATIONS:
        try:
            con.execute(sql)
        except sqlite3.OperationalError:  # column already there
            pass
    app.state.con, app.state.lock = con, threading.Lock()
    app.state.hooks_cv, app.state.in_flight, app.state.futures = threading.Condition(), {}, set()
    app.state.allow_private_webhooks = allow_private_webhooks
    app.state.webhook_sender = make_sender(allow_private_webhooks)
    key = env.get("LLM_API_KEY")
    app.state.llm = functools.partial(ingest.llm_suggest, key, env.get("LLM_BASE_URL", "https://api.openai.com/v1"),
                                      env.get("LLM_MODEL", "gpt-4o-mini")) if key else None

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/healthz", include_in_schema=False)
    def healthz():  # liveness for the container HEALTHCHECK; no auth, no tenant data
        return {"ok": True}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    # ---- auth ----
    @app.get("/auth/config")
    def auth_config():
        return {"dev_login": dev_login, "sso": sso is not None}

    if dev_login:
        @app.post("/auth/dev-login")
        def dev_login_route(body: DevLogin, request: Request, con=DB):
            sign_in(request, body.model_dump(), "dev:" + body.user.strip().casefold())
            audit.log(con, body.tenant, actor(body.model_dump()), "login", {"method": "dev", "role": body.role})
            return body.model_dump()

    if sso:
        @app.get("/auth/login")
        def sso_login(request: Request):
            return RedirectResponse(sso.login_url(request.session, sso.redirect_uri or str(request.url_for("sso_callback"))))

        @app.get("/auth/callback")
        def sso_callback(request: Request, code: str = "", state: str = ""):
            try:  # network calls to the IdP happen outside the app lock
                u = sso.callback(request.session, code, state)
            except (ValueError, KeyError, httpx.HTTPError) as e:
                log.warning("SSO sign-in refused: %s", e)
                raise HTTPException(401, "Sign-in failed.") from None
            uid = u.pop("uid")
            sign_in(request, u, uid)
            with tx(request.app) as con:
                audit.log(con, u["tenant"], actor(u), "login", {"method": "oidc", "role": u["role"]})
            return RedirectResponse("/", status_code=303)

    @app.get("/auth/me")
    def me(u: dict = Depends(who)):
        return {k: u[k] for k in ("user", "tenant", "role")}

    @app.post("/auth/logout")
    def logout(request: Request, con=DB):
        if u := request.session.get("who"):
            audit.log(con, u["tenant"], actor(u), "logout", {})
        request.session.clear()
        return {"ok": True}

    # ---- statements and mapping ----
    @app.get("/api/schema")
    def schema(u: dict = Depends(who)):
        return {"fields": ingest.FIELDS, "required": ingest.REQUIRED}

    @app.post("/api/statements")
    def upload(request: Request, file: UploadFile | None = File(None),
               administrator: str | None = Form(None), u: dict = Depends(writer)):
        # Reading the file and asking the LLM happen outside the app lock; only the database steps take it.
        app_, name = request.app, ((file.filename if file else "") or "").strip()[:255]

        def reject(code: int, msg: str):
            with tx(app_) as con:
                audit.log(con, u["tenant"], actor(u), "upload_rejected", {"filename": name, "status": code, "reason": msg})
            raise HTTPException(code, msg)

        with tx(app_) as con:
            paused = settings_of(con, u["tenant"])["intake_paused"]
        if paused:
            reject(423, "Intake is paused for this client. An admin can resume it in Settings.")
        if file is None:
            reject(422, "file is required.")
        if not name.lower().endswith((".csv", ".xlsx", ".pdf")):
            reject(415, "Upload a .csv, .xlsx or .pdf file.")
        # ponytail: the multipart body is spooled before this check; cap request size at the proxy as well
        data = file.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            reject(413, "File is over 5 MB.")
        adm = " ".join((administrator or "").split())
        if not adm or len(adm) > 120:
            reject(422, "administrator is required (up to 120 characters).")
        sha = hashlib.sha256(data).hexdigest()
        if name.lower().endswith(".xlsx"):
            # zipfile never inflates a member past its declared size, so the declared total bounds the work
            try:
                unzipped = sum(i.file_size for i in zipfile.ZipFile(io.BytesIO(data)).infolist())
            except (zipfile.BadZipFile, ValueError):
                reject(422, "The .xlsx file is damaged (not a valid zip).")
            if unzipped > MAX_UNZIPPED:
                reject(413, "The .xlsx file unpacks to more than 5 MB. A capital account statement is a few hundred rows.")
        pdf_grid = None
        try:
            if name.lower().endswith(".pdf"):  # WO-9: parsed in a killable child process, once; the grid is kept
                pdf_grid = pdfwork.run(ingest.pdf_grid_json, data, tenant=u["tenant"])
                headers, rows = ingest.table(ingest.grid_load(pdf_grid))
            else:
                headers, rows = ingest.read_table(data, name)
        except pdfwork.Busy as e:
            reject(503, str(e))
        except ValueError as e:
            reject(422, str(e))
        if not rows:
            reject(422, "The file has no data rows.")
        sample = [cells for _, cells, _ in rows[:3]]
        with tx(app_) as con:
            saved = con.execute("SELECT * FROM mappings WHERE tenant = ? AND admin_key = ?", (u["tenant"], adm.casefold())).fetchone()
        drifted = None
        if saved and same_headers(headers, saved_headers(saved)):  # loads straight away: check rows now
            by = {ingest.norm(h): t for h, t in json.loads(saved["mapping_json"]).items()}
            used = {"mapping": {h: by[ingest.norm(h)] for h in headers if ingest.norm(h) in by},
                    "date_format": saved["date_format"], "decimal": saved["decimal"]}
            checked = check(rows, used["mapping"], used["date_format"], used["decimal"])
        else:
            drifted, saved = saved, None
        with tx(app_) as con:
            if dup := con.execute("SELECT * FROM statements WHERE tenant = ? AND sha256 = ?", (u["tenant"], sha)).fetchone():
                audit.log(con, u["tenant"], actor(u), "duplicate_file", {"statement_id": dup["id"], "filename": name, "sha256": sha})
                return statement_view(dup) | {"duplicate_file": True}
            cur = con.execute("INSERT INTO statements (tenant, administrator, filename, sha256, content, status, uploaded_by, "
                              "uploaded_at, headers_json, sample_json, pdf_grid_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                              (u["tenant"], adm, name, sha, data, "needs_mapping", u["user"], now(), json.dumps(headers),
                               json.dumps([[ingest.text(r.get(h)) for h in headers] for r in sample]), pdf_grid))
            st = con.execute("SELECT * FROM statements WHERE id = ?", (cur.lastrowid,)).fetchone()
            audit.log(con, u["tenant"], actor(u), "upload",
                      {"statement_id": st["id"], "filename": name, "administrator": adm, "sha256": sha, "rows": len(rows)})
            same = lambda m: m and [m[k] for k in ("mapping_json", "date_format", "decimal")] == [saved[k] for k in ("mapping_json", "date_format", "decimal")]
            if saved and same(con.execute("SELECT * FROM mappings WHERE tenant = ? AND admin_key = ?", (u["tenant"], adm.casefold())).fetchone()):
                return JSONResponse(processed(request, con, u, st, checked, "saved", used), status_code=201)
        suggestion = None
        if app_.state.llm:
            try:
                suggestion = app_.state.llm(headers, sample)
            except Exception as e:
                log.warning("LLM suggestion failed, using heuristic: %s", type(e).__name__)
        suggestion = suggestion or ingest.heuristic_suggest(headers, sample)
        drift = None
        if drifted:  # the administrator changed its columns: say what changed and carry the saved mapping over
            lists, mapping, suggested = ingest.column_drift(headers, saved_headers(drifted), json.loads(drifted["mapping_json"]),
                                                          suggestion["mapping"])
            suggestion = {"mapping": mapping, "date_format": drifted["date_format"], "decimal": drifted["decimal"],
                          "suggested_by": suggestion["suggested_by"] if suggested else "saved"}
            drift = {"administrator": adm} | lists
        with tx(app_) as con:
            con.execute("UPDATE statements SET suggestion_json = ?, drift_json = ? WHERE id = ?",
                        (json.dumps(suggestion), json.dumps(drift) if drift else None, st["id"]))
            audit.log(con, u["tenant"], actor(u), "mapping_suggested", {"statement_id": st["id"], "suggestion": suggestion})
            if drift:  # the API keeps every name; the audit entry and the webhook carry the first DRIFT_NAMES of each
                audit.log(con, u["tenant"], actor(u), "column_drift", {"statement_id": st["id"]} | short(drift))
                announce(request, con, u, st["id"], {"event": "statement.drift", "statement_id": st["id"], "tenant": u["tenant"]} | short(drift))
            st = con.execute("SELECT * FROM statements WHERE id = ?", (st["id"],)).fetchone()
        return JSONResponse(statement_view(st) | {"duplicate_file": False}, status_code=201)

    @app.get("/api/statements")
    def list_statements(u: dict = Depends(who), con=DB):
        rows = con.execute("SELECT * FROM statements WHERE tenant = ? ORDER BY id DESC", (u["tenant"],))
        return [statement_view(r) for r in rows]

    @app.get("/api/statements/{sid}")
    def get_statement(sid: str, u: dict = Depends(who), con=DB):
        return statement_view(owned(con, "statements", sid, u["tenant"]))

    @app.get("/api/statements/{sid}/file")
    def statement_file(sid: str, u: dict = Depends(who), con=DB):
        st = owned(con, "statements", sid, u["tenant"])  # any role of the client; a discarded file too
        audit.log(con, u["tenant"], actor(u), "file_downloaded", {"statement_id": st["id"], "filename": st["filename"]})
        safe = re.sub(r"[^A-Za-z0-9._ -]", "_", st["filename"]).strip(" .") or "statement"
        # filename* (RFC 6266) keeps a non-ASCII name; quote() leaves no quote, semicolon or line break in it
        return Response(st["content"], media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="{safe}"; filename*=UTF-8\'\'{quote(st["filename"], safe="")}',
                                 "X-Content-Type-Options": "nosniff"})

    @app.get("/api/statements/{sid}/pages/{n}.png")
    def statement_page(sid: str, n: str, request: Request, u: dict = Depends(who)):
        with tx(request.app) as con:
            st = owned(con, "statements", sid, u["tenant"])
            sizes = json.loads(st["pdf_grid_json"])["page_sizes"] if st["pdf_grid_json"] else {}
            page = int(n) if n.isascii() and n.isdigit() and n.lstrip("0") in sizes else None
            if page is None:
                raise HTTPException(404, "Not found.")
            hit = con.execute("SELECT png FROM page_images WHERE statement_id = ? AND page = ?", (st["id"], page)).fetchone()
        if hit is None:  # rendered once, in a killable child, outside the lock; repeats come from the table
            try:
                png = pdfwork.run(ingest.pdf_page_png, st["content"], page, tenant=u["tenant"])
            except pdfwork.Busy as e:
                raise HTTPException(503, str(e)) from None
            except ValueError as e:
                raise HTTPException(422, str(e)) from None
            if png is None:
                raise HTTPException(404, "Not found.")
            with tx(request.app) as con:
                con.execute("INSERT OR IGNORE INTO page_images (statement_id, page, png) VALUES (?,?,?)", (st["id"], page, png))
                con.commit()
        else:
            png = hit["png"]
        return Response(png, media_type="image/png", headers={"X-Content-Type-Options": "nosniff"})

    def source_of(request: Request, table: str, oid: str, u: dict) -> tuple:
        """(row, statement, file grid) for a position or an exception of this client; the file is read outside the lock."""
        with tx(request.app) as con:
            row = owned(con, table, oid, u["tenant"])
            if row["source_row"] is None:
                raise HTTPException(404, "Source not recorded for rows loaded before this version.")
            st = con.execute("SELECT * FROM statements WHERE id = ?", (row["statement_id"],)).fetchone()
        return row, st, stored_grid(st)

    @app.get("/api/positions/{pid}/source")
    def position_source(pid: str, request: Request, u: dict = Depends(who)):
        row, st, g = source_of(request, "positions", pid, u)
        return {"position_id": row["id"]} | source_view(st, g, row["source_row"], position_view(row))

    @app.get("/api/exceptions/{eid}/source")
    def exception_source(eid: str, request: Request, u: dict = Depends(who)):
        row, st, g = source_of(request, "exceptions", eid, u)
        used = json.loads(st["processed_json"])
        cells = next((c for _, c, s in ingest.table(g)[1] if s == row["source_row"]), None)
        if cells is None:
            raise HTTPException(404, "Source row not found in the stored file.")
        v, _ = ingest.check_row(cells, used["mapping"], used["date_format"], used["decimal"])
        values = {f: x.isoformat() if f == "as_of_date" else ingest.money_str(x) if f in ingest.MONEY else x for f, x in v.items()}
        return ({"exception_id": row["id"]} | source_view(st, g, row["source_row"], values)
                | {"problems": sorted(json.loads(row["problems_json"]), key=lambda p: p[0])})

    def open_for_mapping(con, sid: str, u: dict):
        st = owned(con, "statements", sid, u["tenant"])
        not_paused(con, u)
        if st["status"] == "awaiting_approval":
            raise HTTPException(409, "A changed mapping for this statement is waiting for a second person.")
        if st["status"] != "needs_mapping":
            raise HTTPException(409, "This statement is already processed.")
        return st

    def not_paused(con, u: dict):
        if settings_of(con, u["tenant"])["intake_paused"]:
            raise HTTPException(423, "Intake is paused for this client. An admin can resume it in Settings.")

    @app.post("/api/statements/{sid}/mapping")
    def confirm_mapping(sid: str, body: MappingIn, request: Request, u: dict = Depends(writer)):
        with tx(request.app) as con:
            st = open_for_mapping(con, sid, u)
        if problem := mapping_problem(body.mapping, json.loads(st["headers_json"]), body.date_format):
            raise HTTPException(422, problem)
        mapping = {h: t for h, t in body.mapping.items() if t}
        new = {"mapping": mapping, "date_format": body.date_format, "decimal": body.decimal}
        checked = check(stored_rows(st), mapping, body.date_format, body.decimal)  # outside the lock
        with tx(request.app) as con:
            st = open_for_mapping(con, sid, u)  # again: it may have changed meanwhile
            return confirm_locked(request, con, u, st, mapping, new, checked)

    def confirm_locked(request, con, u, st, mapping, new, checked):
        saved = con.execute("SELECT * FROM mappings WHERE tenant = ? AND admin_key = ?",
                            (u["tenant"], st["administrator"].casefold())).fetchone()
        same = saved is not None and new == {"mapping": json.loads(saved["mapping_json"]), "date_format": saved["date_format"],
                                             "decimal": saved["decimal"]} and same_headers(json.loads(st["headers_json"]), saved_headers(saved))
        # With two-person on, any mapping that is not exactly the saved one waits, a new administrator's first included.
        if settings_of(con, u["tenant"])["two_person_mapping"] and not same:
            con.execute("UPDATE statements SET status = 'awaiting_approval', pending_json = ?, pending_by = ?, pending_by_id = ? "
                        "WHERE id = ?", (json.dumps(new), u["user"], u["uid"], st["id"]))
            audit.log(con, u["tenant"], actor(u), "mapping_submitted",
                      {"statement_id": st["id"], "administrator": st["administrator"], "submitted_by": u["user"],
                       "submitted_by_id": u["uid"], "first_mapping": saved is None} | new)
            return {"id": st["id"], "status": "awaiting_approval", "positions": 0, "exceptions": 0, "duplicate_file": False}
        save_mapping(con, u["tenant"], st, mapping, new["date_format"], new["decimal"], u["user"])
        audit.log(con, u["tenant"], actor(u), "mapping_confirmed", {"statement_id": st["id"], "administrator": st["administrator"],
                  "mapping": mapping, "date_format": new["date_format"], "decimal": new["decimal"]})
        return processed(request, con, u, st, checked, "confirmed", new)

    def waiting(con, sid: str, u: dict, loads: bool):
        st = owned(con, "statements", sid, u["tenant"])
        if loads:
            not_paused(con, u)
        if st["status"] != "awaiting_approval":
            raise HTTPException(409, "This statement is not waiting for approval.")
        # accounts, not display names; a row from before account ids falls back to the name
        if st["pending_by_id"] == u["uid"] or (st["pending_by_id"] is None and st["pending_by"] == u["user"]):
            raise HTTPException(403, "A second person has to decide on a mapping you changed.")
        return st, json.loads(st["pending_json"])

    @app.post("/api/statements/{sid}/approve")
    def approve_mapping(sid: str, body: NoteIn, request: Request, u: dict = Depends(writer)):
        with tx(request.app) as con:
            st, p = waiting(con, sid, u, loads=True)
        checked = check(stored_rows(st), p["mapping"], p["date_format"], p["decimal"])  # outside the lock
        with tx(request.app) as con:
            st, p2 = waiting(con, sid, u, loads=True)
            if p2 != p:
                raise HTTPException(409, "The waiting mapping changed; open it again.")
            save_mapping(con, u["tenant"], st, p["mapping"], p["date_format"], p["decimal"], st["pending_by"])
            con.execute("UPDATE statements SET pending_json = NULL, pending_by = NULL, pending_by_id = NULL WHERE id = ?", (st["id"],))
            audit.log(con, u["tenant"], actor(u), "mapping_approved", {"statement_id": st["id"], "administrator": st["administrator"],
                      "submitted_by": st["pending_by"], "submitted_by_id": st["pending_by_id"], "approved_by": u["user"],
                      "approved_by_id": u["uid"], "note": body.note} | p)
            return processed(request, con, u, st, checked, "approved", p)

    @app.post("/api/statements/{sid}/reject")
    def reject_mapping(sid: str, body: ResolveIn, u: dict = Depends(writer), con=DB):
        st, p = waiting(con, sid, u, loads=False)
        con.execute("UPDATE statements SET status = 'needs_mapping', pending_json = NULL, pending_by = NULL, pending_by_id = NULL "
                    "WHERE id = ?", (st["id"],))
        audit.log(con, u["tenant"], actor(u), "mapping_rejected", {"statement_id": st["id"], "administrator": st["administrator"],
                  "submitted_by": st["pending_by"], "submitted_by_id": st["pending_by_id"], "rejected_by": u["user"],
                  "rejected_by_id": u["uid"], "note": body.note})
        return statement_view(con.execute("SELECT * FROM statements WHERE id = ?", (st["id"],)).fetchone())

    @app.post("/api/statements/{sid}/discard")
    def discard(sid: str, u: dict = Depends(writer), con=DB):
        st = owned(con, "statements", sid, u["tenant"])
        if st["status"] not in ("needs_mapping", "awaiting_approval"):
            raise HTTPException(409, "Only a file waiting for mapping or approval can be discarded.")
        # the hash is set aside so the same file can be uploaded again; the audit entry keeps the real one
        con.execute("UPDATE statements SET status = 'discarded', pending_json = NULL, pending_by = NULL, pending_by_id = NULL, "
                    "sha256 = ? WHERE id = ?", (f"{st['sha256']}:discarded:{st['id']}", st["id"]))
        audit.log(con, u["tenant"], actor(u), "statement_discarded", {"statement_id": st["id"], "filename": st["filename"],
                  "administrator": st["administrator"], "was": st["status"], "sha256": st["sha256"]})
        return statement_view(con.execute("SELECT * FROM statements WHERE id = ?", (st["id"],)).fetchone())

    # ---- settings ----
    @app.get("/api/settings")
    def get_settings(u: dict = Depends(who), con=DB):
        return settings_of(con, u["tenant"])

    @app.put("/api/settings")
    def put_settings(body: SettingsIn, request: Request, u: dict = Depends(boss), con=DB):
        old = settings_of(con, u["tenant"])
        new = old | {k: v for k, v in body.model_dump().items() if v is not None}
        con.execute("INSERT OR REPLACE INTO settings (tenant, intake_paused, two_person_mapping) VALUES (?,?,?)",
                    (u["tenant"], int(new["intake_paused"]), int(new["two_person_mapping"])))
        if new["intake_paused"] != old["intake_paused"]:
            audit.log(con, u["tenant"], actor(u), "intake_paused" if new["intake_paused"] else "intake_resumed", {})
        if new["two_person_mapping"] != old["two_person_mapping"]:
            audit.log(con, u["tenant"], actor(u), "two_person_mapping_on" if new["two_person_mapping"] else "two_person_mapping_off", {})
        con.commit()
        if old["intake_paused"] and not new["intake_paused"]:  # send what was held while paused, as room allows
            send_held(request.app, con, u["tenant"])
        return new

    # ---- read API ----
    @app.get("/api/positions")
    def positions(fund: str | None = None, u: dict = Depends(who), con=DB):
        sql, args = "SELECT * FROM positions WHERE tenant = ?", [u["tenant"]]
        if fund:
            sql, args = sql + " AND fund_name = ? COLLATE NOCASE", args + [fund.strip()]
        return [position_view(r) for r in con.execute(sql + " ORDER BY id", args)]

    @app.get("/api/portfolio")
    def portfolio(u: dict = Depends(who), con=DB):
        rows = con.execute("""SELECT * FROM positions p WHERE tenant = ? AND id = (
            SELECT id FROM positions q WHERE q.tenant = p.tenant AND q.fund_name = p.fund_name AND q.lp_name = p.lp_name
            ORDER BY as_of_date DESC, id DESC LIMIT 1) ORDER BY fund_name, lp_name""", (u["tenant"],))
        return [{"fund_name": r["fund_name"], "lp_name": r["lp_name"], "currency": r["currency"],
                 "commitment": ingest.money_str(r["commitment"]), "nav": ingest.money_str(r["nav"]),
                 "unfunded": ingest.money_str(r["unfunded"]), "as_of_date": r["as_of_date"]} for r in rows]

    @app.get("/api/exceptions")
    def exceptions(status: Literal["open", "resolved"] | None = None, u: dict = Depends(who), con=DB):
        sql, args = "SELECT * FROM exceptions WHERE tenant = ?", [u["tenant"]]
        if status:
            sql, args = sql + " AND status = ?", args + [status]
        return [exception_view(r) for r in con.execute(sql + " ORDER BY id", args)]

    @app.post("/api/exceptions/{eid}/resolve")
    def resolve(eid: str, body: ResolveIn, u: dict = Depends(writer), con=DB):
        ex = owned(con, "exceptions", eid, u["tenant"])
        if ex["status"] == "resolved":
            raise HTTPException(409, "Already resolved.")
        con.execute("UPDATE exceptions SET status = 'resolved', resolution_note = ?, resolved_by = ?, resolved_at = ? "
                    "WHERE id = ?", (body.note, u["user"], now(), ex["id"]))
        audit.log(con, u["tenant"], actor(u), "exception_resolved", {"exception_id": ex["id"], "note": body.note})
        return exception_view(con.execute("SELECT * FROM exceptions WHERE id = ?", (ex["id"],)).fetchone())

    # ---- webhooks ----
    @app.post("/api/webhooks", status_code=201)
    def add_webhook(body: WebhookIn, request: Request, u: dict = Depends(admin)):
        p = urlparse(body.url)
        if p.scheme not in ("http", "https") or not p.hostname:
            raise HTTPException(422, "The URL must start with http:// or https://.")
        if p.scheme != "https" and not dev_login:
            raise HTTPException(422, "Webhooks need an https URL.")
        # DNS lookup outside the app lock. A host that does not resolve yet is accepted: the sender checks again.
        if not request.app.state.allow_private_webhooks and host_is_global(p.hostname) is False:
            raise HTTPException(422, "url must point to a public address (not loopback, private, link-local or reserved).")
        secret = secrets.token_hex(32)
        with tx(request.app) as con:
            if con.execute("SELECT 1 FROM webhooks WHERE tenant = ? AND url = ?", (u["tenant"], body.url)).fetchone():
                raise HTTPException(409, "This client already has a webhook with that URL.")
            if con.execute("SELECT count(*) FROM webhooks WHERE tenant = ?", (u["tenant"],)).fetchone()[0] >= MAX_WEBHOOKS:
                raise HTTPException(422, f"A client can have at most {MAX_WEBHOOKS} webhooks.")
            cur = con.execute("INSERT INTO webhooks (tenant, url, secret, created_at) VALUES (?,?,?,?)",
                              (u["tenant"], body.url, secret, now()))
            audit.log(con, u["tenant"], actor(u), "webhook_created", {"webhook_id": cur.lastrowid, "url": origin(body.url)})
        return {"id": cur.lastrowid, "url": body.url, "secret": secret}

    @app.get("/api/webhooks")
    def list_webhooks(u: dict = Depends(admin), con=DB):
        return [{"id": r["id"], "url": r["url"], "created_at": r["created_at"]}
                for r in con.execute("SELECT * FROM webhooks WHERE tenant = ? ORDER BY id", (u["tenant"],))]

    @app.delete("/api/webhooks/{wid}", status_code=204)
    def delete_webhook(wid: str, u: dict = Depends(admin), con=DB):
        w = owned(con, "webhooks", wid, u["tenant"])
        con.execute("DELETE FROM webhooks WHERE id = ?", (w["id"],))
        dropped = con.execute("DELETE FROM held_hooks WHERE webhook_id = ? AND tenant = ?", (w["id"], u["tenant"])).rowcount
        audit.log(con, u["tenant"], actor(u), "webhook_deleted", {"webhook_id": w["id"], "url": origin(w["url"])}
                  | ({"held_events_dropped": dropped} if dropped else {}))
        return Response(status_code=204)

    # ---- audit ----
    @app.get("/api/audit")
    def audit_list(u: dict = Depends(who), con=DB):
        return audit_entries(con, u["tenant"])

    @app.get("/api/audit/export")
    def audit_export(u: dict = Depends(boss), con=DB):
        audit.log(con, u["tenant"], actor(u), "audit_exported", {})
        files = {"audit.jsonl": "".join(json.dumps(e, sort_keys=True) + "\n" for e in audit_entries(con, u["tenant"])),
                 "verify.json": json.dumps(audit.verify(con), indent=1) + "\n"}
        files["manifest.txt"] = "".join(f"{hashlib.sha256(v.encode()).hexdigest()}  {k}\n" for k, v in files.items())
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for k, v in files.items():
                z.writestr(k, v)
        name = f"audit-{datetime.now(UTC):%Y%m%d-%H%M%S}.zip"
        return Response(buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/monitoring")
    def monitoring(u: dict = Depends(who), con=DB):
        t = u["tenant"]
        ts = lambda s: datetime.fromisoformat(s).timestamp()
        uploaded, took, how = {}, [], Counter()
        for r in con.execute("SELECT ts, type, payload_json FROM audit WHERE tenant = ? AND type IN "
                             "('upload', 'statement_processed') ORDER BY id", (t,)):
            p = json.loads(r["payload_json"])
            if r["type"] == "upload":
                uploaded[p["statement_id"]] = ts(r["ts"])
            else:
                how[p["mapping"]] += 1
                if p["statement_id"] in uploaded:
                    took.append(ts(r["ts"]) - uploaded[p["statement_id"]])
        rules = Counter(c for r in con.execute("SELECT problems_json FROM exceptions WHERE tenant = ?", (t,))
                        for c in {code for code, _ in json.loads(r[0])})
        done = sum(how.values())
        return {"processed": done, "straight_through": how["saved"],
                "straight_through_rate": round(how["saved"] / done, 4) if done else None,
                "median_seconds": statistics.median(took) if took else None,
                "exceptions_by_administrator": [dict(r) for r in con.execute(
                    "SELECT s.administrator, count(*) AS total, sum(e.status = 'open') AS open FROM exceptions e "
                    "JOIN statements s ON s.id = e.statement_id WHERE e.tenant = ? GROUP BY s.administrator "
                    "ORDER BY total DESC, s.administrator", (t,))],
                "rules": [{"rule": c, "rows": n} for c, n in sorted(rules.items(), key=lambda x: (-x[1], x[0]))],
                "drift_by_administrator": drift_by_administrator(con, t)}

    @app.get("/api/audit/verify")
    def audit_verify(u: dict = Depends(who), con=DB):
        v = audit.verify(con)
        if u["role"] != "admin":  # the chain is global: only an admin sees its size; others get their own count
            v["events"] = con.execute("SELECT count(*) FROM audit WHERE tenant = ?", (u["tenant"],)).fetchone()[0]
        return v

    # ---- pricing ----
    @app.get("/api/rollforward")
    def rollforward(fund: str | None = None, lp: str | None = None, reference_date: str | None = None,
                    close_date: str | None = None, u: dict = Depends(who), con=DB):
        return roll(con, u["tenant"], fund, lp, reference_date, close_date)

    @app.post("/api/cashflows", status_code=201)
    def add_cashflow(body: CashflowIn, u: dict = Depends(writer), con=DB):
        if body.type not in ("call", "distribution"):
            raise HTTPException(422, "The type must be call or distribution.")
        amount = number(body.amount, "amount")
        if amount <= 0:
            raise HTTPException(422, "The amount must be above zero.")
        on = day(body.date, "date")
        held = interest_positions(con, u["tenant"], body.fund_name, body.lp_name)
        if not held:
            raise HTTPException(404, "No loaded positions for this fund and LP.")
        latest = max(p["as_of_date"] for p in held)
        if on <= latest:
            raise HTTPException(422, f"The date must be after the latest statement, dated {latest.isoformat()}: "
                                     "that statement already includes flows up to its date.")
        if any(f["date"] == on.isoformat() and f["type"] == body.type and Decimal(f["amount"]) == amount
               for f in interest_flows(con, u["tenant"], body.fund_name, body.lp_name)):
            raise HTTPException(409, "The same notice (date, type and amount) is already recorded for this interest.")
        fund, lp = held[-1]["fund_name"], held[-1]["lp_name"]
        cur = con.execute("INSERT INTO cashflows (tenant, fund_name, lp_name, date, type, amount, note, created_by, created_at) "
                          "VALUES (?,?,?,?,?,?,?,?,?)", (u["tenant"], fund, lp, on.isoformat(), body.type,
                                                         str(amount), body.note, u["user"], now()))
        out = shown(next(f for f in interest_flows(con, u["tenant"], fund, lp) if f["id"] == cur.lastrowid))
        audit.log(con, u["tenant"], actor(u), "cashflow_added", {k: out[k] for k in ("id", "fund_name", "lp_name", "date", "type", "amount")})
        return out

    @app.get("/api/cashflows")
    def list_cashflows(fund: str | None = None, lp: str | None = None, u: dict = Depends(who), con=DB):
        return [shown(f) for f in interest_flows(con, u["tenant"], fund, lp)]

    @app.post("/api/bids", status_code=201)
    def add_bid(body: BidIn, u: dict = Depends(writer), con=DB):
        if not body.bidder:
            raise HTTPException(422, "Add a bidder.")
        pct = number(body.pct_of_nav, "bid as % of NAV")
        rf = roll(con, u["tenant"], body.fund_name, body.lp_name, body.reference_date, body.close_date)
        try:
            bid = pricing.price_bid(rf, pct)
        except ValueError:
            raise HTTPException(422, "The bid must be above 0% and at most 200% of NAV, with up to 4 decimal places.") from None
        for r in con.execute("SELECT body_json FROM bids WHERE tenant = ?", (u["tenant"],)):
            b = json.loads(r["body_json"])
            if (ikey(b["fund_name"]), ikey(b["lp_name"]), b["reference_date"], b["close_date"], ikey(b["bidder"])) == (
                    ikey(rf["fund_name"]), ikey(rf["lp_name"]), rf["reference_date"], rf["close_date"], ikey(body.bidder)) \
                    and Decimal(b["pct_of_nav"]) == pct:
                raise HTTPException(409, "This bid is already saved.")
        out = {"fund_name": rf["fund_name"], "lp_name": rf["lp_name"], "currency": rf["currency"],
               "reference_date": rf["reference_date"], "close_date": rf["close_date"], "bidder": body.bidder,
               "nav_reference": rf["nav_reference"], "adjusted_nav": rf["adjusted_nav"], "unfunded_close": rf["unfunded_close"],
               "calls_since": rf["calls_since"], "distributions_since": rf["distributions_since"]} | bid \
              | {"created_by": u["user"], "created_at": now()}
        cur = con.execute("INSERT INTO bids (tenant, fund_name, lp_name, body_json, implied, created_at) VALUES (?,?,?,?,?,?)",
                          (u["tenant"], rf["fund_name"], rf["lp_name"], json.dumps(out), bid["implied_pct_of_adjusted_nav"], out["created_at"]))
        out = {"id": cur.lastrowid} | out
        audit.log(con, u["tenant"], actor(u), "bid_saved", {k: out[k] for k in ("id", "fund_name", "lp_name", "reference_date",
                  "close_date", "bidder", "pct_of_nav", "settlement_price", "implied_pct_of_adjusted_nav")})
        return out

    @app.get("/api/bids")
    def list_bids(fund: str | None = None, lp: str | None = None, u: dict = Depends(who), con=DB):
        rows = [{"id": r["id"]} | json.loads(r["body_json"]) for r in con.execute("SELECT * FROM bids WHERE tenant = ?", (u["tenant"],))
                if (fund is None or ikey(r["fund_name"]) == ikey(fund)) and (lp is None or ikey(r["lp_name"]) == ikey(lp))]
        # best first: highest implied % of adjusted NAV, nulls last, then oldest
        return sorted(rows, key=lambda b: (b["implied_pct_of_adjusted_nav"] is None,
                                           -Decimal(b["implied_pct_of_adjusted_nav"] or 0), b["id"]))

    return app


def jsonable(errors: list) -> list:
    return json.loads(json.dumps(errors, default=str))


NAMES = {"note": "a note", "url": "a URL", "user": "a name", "tenant": "a client", "role": "a role", "bidder": "a bidder",
         "fund_name": "a fund", "lp_name": "an LP", "date": "a date", "type": "a type", "amount": "an amount",
         "pct_of_nav": "a bid as % of NAV", "reference_date": "a reference date", "close_date": "a closing date",
         "mapping": "a mapping", "date_format": "a date format", "decimal": "a decimal mark", "file": "a file",
         "administrator": "an administrator"}
TOO_LONG = {"note": "Notes are", "url": "URLs are", "bidder": "Bidder names are", "user": "Names are"}


def plain(errors: list) -> str:
    """Pydantic's errors as sentences a person can act on: "Add a note.", "Notes are up to 2,000 characters." """
    out = []
    for e in errors:
        field = next((x for x in reversed(e.get("loc", ())) if isinstance(x, str) and x not in ("body", "query")), "")
        name, kind, ctx = NAMES.get(field, field.replace("_", " ") or "the request"), e.get("type", ""), e.get("ctx") or {}
        if kind in ("missing", "string_too_short"):
            out.append(f"Add {name}.")
        elif kind == "string_too_long":
            out.append(f"{TOO_LONG.get(field, field.replace('_', ' ').capitalize() + ' is')} up to {ctx.get('max_length', 0):,} characters.")
        elif kind == "literal_error":
            out.append(f"Choose {name}: {ctx.get('expected', '')}.")
        elif kind == "json_invalid":
            out.append("The request body is not valid JSON.")
        else:
            out.append(f"Check {name}: {e.get('msg', 'not valid')}.")
    return " ".join(dict.fromkeys(out)) or "Check the request."


# The served app reads the repo's .env under the real environment (a variable already set always wins).
# Apps made by create_app() in tests see os.environ only, so a key in .env never reaches a test run.
_env = read_env(ROOT / ".env") | dict(os.environ)
app = create_app(_env.get("HUB_DB", "hub.db"), dev_login=_env.get("HUB_DEV_LOGIN") == "1", require_secret=True, env=_env)
