"""Secondaries Onboarding Hub: map administrator statements to one schema, check them, serve clean positions."""
from __future__ import annotations

import functools
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import secrets
import socket
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, StringConstraints
from starlette.middleware.sessions import SessionMiddleware

from . import audit, ingest
from .oidc import OIDC

log = logging.getLogger("hub")
MAX_BYTES = 5 * 1024 * 1024
MAX_WEBHOOKS = 5
WEBHOOK_DEADLINE = 5.0  # seconds, total, per delivery
# ponytail: a receiver that dribbles bytes keeps one worker busy until httpx's per-phase timeouts give up;
# the request has long returned by then. Pool size caps how many such sends run at once.
_webhook_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="webhook")
STATIC = Path(__file__).parent / "static"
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
  type TEXT NOT NULL, payload_json TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
"""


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
        # ponytail: httpx resolves the host again on connect, so DNS rebinding between check and connect is possible;
        # pin the checked IP in a custom transport if that matters
        if not allow_private and host_is_global(urlparse(url).hostname) is not True:
            log.warning("webhook to %s refused: host is not a public address", origin(url))
            return False
        try:
            httpx.post(url, content=body, headers=headers, timeout=WEBHOOK_DEADLINE, follow_redirects=False).raise_for_status()
            return True
        except httpx.HTTPError as e:
            log.warning("webhook to %s failed: %s", origin(url), type(e).__name__)
            return False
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
    u = request.session.get("who")
    if not u:
        raise HTTPException(401, "Not signed in.")
    return u


def writer(u: dict = Depends(who)) -> dict:
    if u["role"] not in ("admin", "analyst"):
        raise HTTPException(403, "Your role cannot change data.")
    return u


def admin(u: dict = Depends(who)) -> dict:
    if u["role"] != "admin":
        raise HTTPException(403, "Only an admin can manage webhooks.")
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
    if r["status"] == "needs_mapping":
        out |= {"headers": json.loads(r["headers_json"]), "sample_rows": json.loads(r["sample_json"]),
                "suggestion": json.loads(r["suggestion_json"] or "null")}
    return out


def position_view(r) -> dict:
    out = {k: r[k] for k in ("id", "statement_id", "fund_name", "lp_name", "as_of_date", "currency")}
    return out | {f: ingest.money_str(r[f]) for f in ingest.MONEY}


def exception_view(r) -> dict:
    problems = sorted(json.loads(r["problems_json"]), key=lambda p: p[0])
    return {"id": r["id"], "statement_id": r["statement_id"], "row_number": r["row_number"],
            "rules": sorted({c for c, _ in problems}), "reasons": [m for _, m in problems],
            "reasons_by_rule": {c: " ".join(m for cc, m in problems if cc == c) for c, _ in problems},
            "raw": json.loads(r["raw_json"]), "status": r["status"], "resolution_note": r["resolution_note"],
            "resolved_by": r["resolved_by"], "resolved_at": r["resolved_at"]}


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


def process(con, st, mapping: dict, date_format: str, dec: str) -> tuple[int, int]:
    """Check every row; clean rows become positions, the rest exceptions. Returns (positions, exceptions)."""
    headers, rows = ingest.read_table(st["content"], st["filename"])
    key = lambda f, l, d: (" ".join(f.split()).casefold(), " ".join(l.split()).casefold(), d)
    loaded = {key(r["fund_name"], r["lp_name"], r["as_of_date"])
              for r in con.execute("SELECT fund_name, lp_name, as_of_date FROM positions WHERE tenant = ?", (st["tenant"],))}
    seen, npos, nexc = set(), 0, 0
    for n, cells in rows:
        v, problems = ingest.check_row(cells, mapping, date_format, dec)
        if all(f in v for f in ("fund_name", "lp_name", "as_of_date")):
            k = key(v["fund_name"], v["lp_name"], v["as_of_date"].isoformat())
            if k in seen or k in loaded:
                problems.append(("R5_duplicate", "Same fund, LP and date already appear earlier in this file." if k in seen
                                 else "Same fund, LP and date are already loaded from another statement."))
            seen.add(k)
        if problems:
            con.execute("INSERT INTO exceptions (tenant, statement_id, row_number, problems_json, raw_json) VALUES (?,?,?,?,?)",
                        (st["tenant"], st["id"], n, json.dumps(problems), json.dumps({h: ingest.text(c) for h, c in cells.items()})))
            nexc += 1
        else:
            cols = ["fund_name", "lp_name", "as_of_date", "currency", *ingest.MONEY]
            con.execute(f"INSERT INTO positions (tenant, statement_id, {', '.join(cols)}) VALUES (?,?{',?' * len(cols)})",
                        (st["tenant"], st["id"], *[v[c].isoformat() if c == "as_of_date" else str(v[c]) for c in cols]))
            npos += 1
    con.execute("UPDATE statements SET status = 'processed', positions = ?, exceptions = ? WHERE id = ?",
                (npos, nexc, st["id"]))
    return npos, nexc


def deliver(app, tenant: str, who_: str, statement_id: int, body: bytes, hooks: list) -> None:
    """Runs as a background task after the response, outside the app lock. Each send has a total deadline."""
    for wid, url, secret in hooks:
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        fut = _webhook_pool.submit(app.state.webhook_sender, url, body,
                                   {"Content-Type": "application/json", "X-Hub-Signature-256": sig})
        try:
            ok = fut.result(timeout=WEBHOOK_DEADLINE) is not False
        except Exception as e:
            log.warning("webhook to %s failed: %s", origin(url), type(e).__name__)
            ok = False
        with tx(app) as con:
            audit.log(con, tenant, who_, "webhook_sent" if ok else "webhook_failed",
                      {"webhook_id": wid, "url": origin(url), "statement_id": statement_id})


def processed(request: Request, tasks: BackgroundTasks, con, u: dict, st, mapping: dict, date_format: str, dec: str, how: str) -> dict:
    npos, nexc = process(con, st, mapping, date_format, dec)
    audit.log(con, u["tenant"], actor(u), "statement_processed",
              {"statement_id": st["id"], "positions": npos, "exceptions": nexc, "mapping": how})
    body = json.dumps({"event": "statement.processed", "statement_id": st["id"], "tenant": u["tenant"],
                       "positions": npos, "exceptions": nexc}, separators=(",", ":")).encode()
    hooks = [(w["id"], w["url"], w["secret"])
             for w in con.execute("SELECT * FROM webhooks WHERE tenant = ? ORDER BY id", (u["tenant"],))]
    if hooks:
        tasks.add_task(deliver, request.app, u["tenant"], actor(u), st["id"], body, hooks)
    return {"id": st["id"], "status": "processed", "positions": npos, "exceptions": nexc, "duplicate_file": False}


# ---- app ----

def create_app(db_path: str, dev_login: bool = False, allow_private_webhooks: bool | None = None,
               require_secret: bool = False) -> FastAPI:
    """allow_private_webhooks (or env HUB_ALLOW_PRIVATE_WEBHOOKS=1) lets webhooks reach loopback/private hosts.
    Off by default; for local testing only. require_secret: refuse to start without HUB_SESSION_SECRET unless
    dev login is on (the served module-level app sets it; otherwise a random per-process key is used)."""
    if allow_private_webhooks is None:
        allow_private_webhooks = os.environ.get("HUB_ALLOW_PRIVATE_WEBHOOKS") == "1"
    oidc_env = [os.environ.get(k) for k in ("OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET")]
    if any(oidc_env) and not all(oidc_env):
        raise RuntimeError("Set all of OIDC_ISSUER, OIDC_CLIENT_ID and OIDC_CLIENT_SECRET, or none.")
    if all(oidc_env) and dev_login:
        raise RuntimeError("Dev login and OIDC are both configured; turn one off.")
    sso = OIDC(*oidc_env, os.environ.get("OIDC_TENANT_CLAIM"), os.environ.get("OIDC_REDIRECT_URI")) if all(oidc_env) else None
    session_secret = os.environ.get("HUB_SESSION_SECRET")

    @asynccontextmanager
    async def lifespan(_app):
        # Checked when the server starts, not in create_app: the module-level `app` is built on import (contract).
        if require_secret and not dev_login and not session_secret:
            raise RuntimeError("HUB_SESSION_SECRET is required unless HUB_DEV_LOGIN=1.")
        yield

    app = FastAPI(title="Secondaries Onboarding Hub", lifespan=lifespan)
    # Secure cookie always, except with dev login (plain http on localhost) unless HUB_HTTPS_ONLY=1 asks for it.
    app.add_middleware(SessionMiddleware, secret_key=session_secret or secrets.token_hex(32), same_site="lax",
                       https_only=not dev_login or os.environ.get("HUB_HTTPS_ONLY") == "1", max_age=8 * 3600)
    con = sqlite3.connect(db_path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    app.state.con, app.state.lock = con, threading.Lock()
    app.state.allow_private_webhooks = allow_private_webhooks
    app.state.webhook_sender = make_sender(allow_private_webhooks)
    key = os.environ.get("LLM_API_KEY")
    app.state.llm = functools.partial(ingest.llm_suggest, key, os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"),
                                      os.environ.get("LLM_MODEL", "gpt-4o-mini")) if key else None

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    # ---- auth ----
    @app.get("/auth/config")
    def auth_config():
        return {"dev_login": dev_login, "sso": sso is not None}

    if dev_login:
        @app.post("/auth/dev-login")
        def dev_login_route(body: DevLogin, request: Request, con=DB):
            request.session["who"] = body.model_dump()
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
            request.session["who"] = u
            with tx(request.app) as con:
                audit.log(con, u["tenant"], actor(u), "login", {"method": "oidc", "role": u["role"]})
            return RedirectResponse("/", status_code=303)

    @app.get("/auth/me")
    def me(u: dict = Depends(who)):
        return u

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
    def upload(request: Request, tasks: BackgroundTasks, file: UploadFile | None = File(None),
               administrator: str | None = Form(None), u: dict = Depends(writer)):
        # Reading the file and asking the LLM happen outside the app lock; only the database steps take it.
        app_, name = request.app, ((file.filename if file else "") or "").strip()[:255]

        def reject(code: int, msg: str):
            with tx(app_) as con:
                audit.log(con, u["tenant"], actor(u), "upload_rejected", {"filename": name, "status": code, "reason": msg})
            raise HTTPException(code, msg)

        if file is None:
            reject(422, "file is required.")
        if not name.lower().endswith((".csv", ".xlsx")):
            reject(415, "Upload a .csv or .xlsx file.")
        # ponytail: the multipart body is spooled before this check; cap request size at the proxy as well
        data = file.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            reject(413, "File is over 5 MB.")
        adm = " ".join((administrator or "").split())
        if not adm or len(adm) > 120:
            reject(422, "administrator is required (up to 120 characters).")
        sha = hashlib.sha256(data).hexdigest()
        try:
            headers, rows = ingest.read_table(data, name)
        except ValueError as e:
            reject(422, str(e))
        sample = [cells for _, cells in rows[:3]]
        with tx(app_) as con:
            if dup := con.execute("SELECT * FROM statements WHERE tenant = ? AND sha256 = ?", (u["tenant"], sha)).fetchone():
                audit.log(con, u["tenant"], actor(u), "duplicate_file", {"statement_id": dup["id"], "filename": name, "sha256": sha})
                return statement_view(dup) | {"duplicate_file": True}
            cur = con.execute("INSERT INTO statements (tenant, administrator, filename, sha256, content, status, uploaded_by, "
                              "uploaded_at, headers_json, sample_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (u["tenant"], adm, name, sha, data, "needs_mapping", u["user"], now(), json.dumps(headers),
                               json.dumps([[ingest.text(r.get(h)) for h in headers] for r in sample])))
            st = con.execute("SELECT * FROM statements WHERE id = ?", (cur.lastrowid,)).fetchone()
            audit.log(con, u["tenant"], actor(u), "upload",
                      {"statement_id": st["id"], "filename": name, "administrator": adm, "sha256": sha, "rows": len(rows)})
            saved = con.execute("SELECT * FROM mappings WHERE tenant = ? AND admin_key = ?", (u["tenant"], adm.casefold())).fetchone()
            if saved and set(json.loads(saved["mapping_json"])) <= set(headers):
                res = processed(request, tasks, con, u, st, json.loads(saved["mapping_json"]), saved["date_format"], saved["decimal"], "saved")
                return JSONResponse(res, status_code=201)
        suggestion = None
        if app_.state.llm:
            try:
                suggestion = app_.state.llm(headers, sample)
            except Exception as e:
                log.warning("LLM suggestion failed, using heuristic: %s", type(e).__name__)
        suggestion = suggestion or ingest.heuristic_suggest(headers, sample)
        with tx(app_) as con:
            con.execute("UPDATE statements SET suggestion_json = ? WHERE id = ?", (json.dumps(suggestion), st["id"]))
            audit.log(con, u["tenant"], actor(u), "mapping_suggested", {"statement_id": st["id"], "suggestion": suggestion})
            st = con.execute("SELECT * FROM statements WHERE id = ?", (st["id"],)).fetchone()
        return JSONResponse(statement_view(st) | {"duplicate_file": False}, status_code=201)

    @app.get("/api/statements")
    def list_statements(u: dict = Depends(who), con=DB):
        rows = con.execute("SELECT * FROM statements WHERE tenant = ? ORDER BY id DESC", (u["tenant"],))
        return [statement_view(r) for r in rows]

    @app.get("/api/statements/{sid}")
    def get_statement(sid: str, u: dict = Depends(who), con=DB):
        return statement_view(owned(con, "statements", sid, u["tenant"]))

    @app.post("/api/statements/{sid}/mapping")
    def confirm_mapping(sid: str, body: MappingIn, request: Request, tasks: BackgroundTasks, u: dict = Depends(writer), con=DB):
        st = owned(con, "statements", sid, u["tenant"])
        if st["status"] != "needs_mapping":
            raise HTTPException(409, "This statement is already processed.")
        if problem := mapping_problem(body.mapping, json.loads(st["headers_json"]), body.date_format):
            raise HTTPException(422, problem)
        mapping = {h: t for h, t in body.mapping.items() if t}
        con.execute("INSERT OR REPLACE INTO mappings VALUES (?,?,?,?,?,?,?)", (u["tenant"], st["administrator"].casefold(),
                    json.dumps(mapping), body.date_format, body.decimal, u["user"], now()))
        audit.log(con, u["tenant"], actor(u), "mapping_confirmed", {"statement_id": st["id"], "administrator": st["administrator"],
                  "mapping": mapping, "date_format": body.date_format, "decimal": body.decimal})
        return processed(request, tasks, con, u, st, mapping, body.date_format, body.decimal, "confirmed")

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
            raise HTTPException(422, "url must be an http or https URL.")
        # DNS lookup outside the app lock. A host that does not resolve yet is accepted: the sender checks again.
        if not request.app.state.allow_private_webhooks and host_is_global(p.hostname) is False:
            raise HTTPException(422, "url must point to a public address (not loopback, private, link-local or reserved).")
        secret = secrets.token_hex(32)
        with tx(request.app) as con:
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
        audit.log(con, u["tenant"], actor(u), "webhook_deleted", {"webhook_id": w["id"], "url": origin(w["url"])})
        return Response(status_code=204)

    # ---- audit ----
    @app.get("/api/audit")
    def audit_list(u: dict = Depends(who), con=DB):
        return [{"id": r["id"], "ts": r["ts"], "actor": r["actor"], "type": r["type"], "event": r["type"],
                 "payload": json.loads(r["payload_json"]), "prev_hash": r["prev_hash"], "hash": r["hash"]}
                for r in con.execute("SELECT * FROM audit WHERE tenant = ? ORDER BY id", (u["tenant"],))]

    @app.get("/api/audit/verify")
    def audit_verify(u: dict = Depends(who), con=DB):
        v = audit.verify(con)
        if u["role"] != "admin":  # the chain is global: only an admin sees its size; others get their own count
            v["events"] = con.execute("SELECT count(*) FROM audit WHERE tenant = ?", (u["tenant"],)).fetchone()[0]
        return v

    return app


app = create_app(os.environ.get("HUB_DB", "hub.db"), dev_login=os.environ.get("HUB_DEV_LOGIN") == "1", require_secret=True)
