"""Append-only, hash-chained event log (same pattern as agent-payments-desk/desk/audit.py).
Each row stores the previous row's hash and sha256(prev_hash + canonical JSON of the row), so an edited or
deleted row breaks the chain. One chain for all tenants; each tenant reads only its own rows.

ponytail: the chain lives in the same database as the data, so it is tamper-evident, not tamper-proof.
Someone who can rewrite the whole table can recompute every hash. To close that, publish the latest hash
somewhere the hub cannot write (another system, a signed daily digest).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextvars import ContextVar
from datetime import UTC, datetime

GENESIS = "0" * 64
request_id: ContextVar[str | None] = ContextVar("request_id", default=None)  # set per request by the app


def _digest(prev_hash: str, id_: int, ts: str, tenant: str, actor: str, type_: str, payload_json: str,
            rid: str | None = None) -> str:
    row = [id_, ts, tenant, actor, type_, payload_json] + ([rid] if rid is not None else [])  # older rows have no id
    body = json.dumps(row, separators=(",", ":"))
    return hashlib.sha256((prev_hash + body).encode()).hexdigest()


def log(con: sqlite3.Connection, tenant: str, actor: str, type_: str, payload: dict, rid: str | None = None) -> None:
    """The new entry's id is one past the highest id ever written (sqlite_sequence), and its hash covers that id
    and the request id. If the newest entries were deleted, the new one leaves a gap in the ids that verify reports."""
    rid = rid or request_id.get()
    seq = con.execute("SELECT seq FROM sqlite_sequence WHERE name = 'audit'").fetchone()
    id_ = (seq["seq"] if seq else 0) + 1
    last = con.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = last["hash"] if last else GENESIS
    ts = datetime.now(UTC).isoformat(timespec="seconds")
    payload_json = json.dumps(payload, sort_keys=True, default=str)
    con.execute("INSERT INTO audit (id, ts, tenant, actor, type, payload_json, prev_hash, hash, request_id) "
                "VALUES (?,?,?,?,?,?,?,?,?)", (id_, ts, tenant, actor, type_, payload_json, prev_hash,
                                              _digest(prev_hash, id_, ts, tenant, actor, type_, payload_json, rid), rid))
    con.commit()


def verify(con: sqlite3.Connection) -> dict:
    """Walk the whole chain from the start; report the first entry that does not match."""
    prev_hash, count, last = GENESIS, 0, 0
    for e in con.execute("SELECT * FROM audit ORDER BY id"):
        want = _digest(prev_hash, e["id"], e["ts"], e["tenant"], e["actor"], e["type"], e["payload_json"], e["request_id"])
        if e["id"] != last + 1 or e["prev_hash"] != prev_hash or e["hash"] != want:  # AUTOINCREMENT ids have no gaps
            return {"ok": False, "events": count, "broken_at": last + 1}  # the first entry missing or changed
        prev_hash, count, last = e["hash"], count + 1, e["id"]
    written = con.execute("SELECT seq FROM sqlite_sequence WHERE name = 'audit'").fetchone()
    if written and written["seq"] != last:  # newest rows removed: the rest still chains, the counter does not
        return {"ok": False, "events": count, "broken_at": last + 1}
    return {"ok": True, "events": count, "broken_at": None}
