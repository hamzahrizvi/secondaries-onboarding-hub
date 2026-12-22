"""SSO end to end against a real, independent OpenID provider (panva/node-oidc-provider, tests/idp/server.mjs).
The provider and the hub run as subprocesses on free ports; httpx follows the provider's own login and consent
forms. The hub's session cookie is Secure, so it is passed by hand (see test_sso.py)."""
import base64
import html
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import ROOT, SAMPLES
from test_sso import cookie_of, get

IDP = ROOT / "tests" / "idp"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_up(url: str, proc) -> None:
    for _ in range(150):
        assert proc.poll() is None, f"{url} exited early"
        try:
            if httpx.get(url, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise AssertionError(f"{url} never came up")


@pytest.fixture(scope="module")
def servers(tmp_path_factory):
    node = shutil.which("node")
    if not node or not (IDP / "node_modules" / "oidc-provider").is_dir():
        why = "needs node and `npm ci` in tests/idp"
        (pytest.fail if os.environ.get("CI") else pytest.skip)(why)
    tmp = tmp_path_factory.mktemp("oidc_real")
    idp_port, hub_port = free_port(), free_port()
    idp_url, hub_url = f"http://127.0.0.1:{idp_port}", f"http://127.0.0.1:{hub_port}"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OIDC_", "HUB_", "LLM_"))} | {
        "HUB_DB": str(tmp / "hub.db"), "HUB_SESSION_SECRET": "t" * 32, "HUB_DEV_LOGIN": "0",
        "OIDC_ISSUER": idp_url, "OIDC_CLIENT_ID": "hub", "OIDC_CLIENT_SECRET": "test-secret",
        "OIDC_TENANT_CLAIM": "client"}
    log = open(tmp / "servers.log", "w")
    procs = [subprocess.Popen([node, str(IDP / "server.mjs"), str(idp_port), f"{hub_url}/auth/callback"],
                              stdout=log, stderr=log),
             subprocess.Popen([sys.executable, "-m", "uvicorn", "hub.main:app", "--host", "127.0.0.1",
                               "--port", str(hub_port)], cwd=ROOT, env=env, stdout=log, stderr=log)]
    try:
        wait_up(f"{idp_url}/.well-known/openid-configuration", procs[0])
        wait_up(f"{hub_url}/healthz", procs[1])
        yield idp_url, hub_url
    finally:
        for p in procs:
            p.terminate()
            p.wait(10)
        log.close()


def start(hub_url, login):
    """Hub /auth/login, then the provider's login and consent pages in a fresh browser (cookie jar).
    Returns (hub cookie, callback URL, prompts answered)."""
    r = get(f"{hub_url}/auth/login")
    assert r.status_code in (302, 303, 307), r.text
    cookie, url, prompts = cookie_of(r), r.headers["location"], []
    with httpx.Client(timeout=10) as browser:
        for _ in range(12):
            if url.startswith(hub_url):
                return cookie, url, prompts
            r = browser.get(url)
            if not r.is_redirect:
                assert r.status_code == 200, r.text
                action = html.unescape(re.search(r'<form[^>]*action="([^"]+)"', r.text).group(1))
                prompt = re.search(r'name="prompt" value="(\w+)"', r.text).group(1)
                prompts.append(prompt)
                r = browser.post(urljoin(str(r.url), action),
                                 data={"prompt": prompt} | ({"login": login, "password": "x"} if prompt == "login" else {}))
                assert r.is_redirect, r.text
            url = urljoin(str(r.url), r.headers["location"])
    raise AssertionError("never got back to the hub")


def sign_in(hub_url, login):
    cookie, cb, prompts = start(hub_url, login)
    r = get(cb, cookie)
    assert r.status_code == 303 and r.headers["location"] == "/", r.text
    return cookie_of(r, cookie), prompts


def session_of(cookie):  # Starlette's session cookie is signed base64 JSON: readable, not forgeable
    return json.loads(base64.b64decode(cookie.split(".")[0]))


def test_real_idp_sign_in_tenants_and_sign_out(servers):
    idp_url, hub_url = servers
    erin, prompts = sign_in(hub_url, "erin")
    assert prompts == ["login", "consent"]  # the provider's own pages, not an auto-approve
    assert get(f"{hub_url}/auth/me", erin).json() == {"user": "erin", "tenant": "acme", "role": "analyst"}
    assert session_of(erin)["uid"] == f"{idp_url}|erin"
    with open(SAMPLES / "larchwick_fund_services_2026Q3.csv", "rb") as f:
        up = httpx.post(f"{hub_url}/api/statements", headers={"Cookie": f"session={erin}"}, timeout=10,
                        data={"administrator": "Larchwick Fund Services"}, files={"file": f})
    assert up.status_code in (200, 201), up.text

    mx, _ = sign_in(hub_url, "max")
    assert get(f"{hub_url}/auth/me", mx).json() == {"user": "max", "tenant": "globex", "role": "admin"}
    assert session_of(mx)["uid"] == f"{idp_url}|max"
    assert get(f"{hub_url}/api/statements", mx).json() == []
    assert get(f"{hub_url}/api/statements/{up.json()['id']}", mx).status_code == 404
    assert [s["id"] for s in get(f"{hub_url}/api/statements", erin).json()] == [up.json()["id"]]

    out = httpx.post(f"{hub_url}/auth/logout", headers={"Cookie": f"session={erin}"}, timeout=10)
    assert out.status_code == 200
    assert get(f"{hub_url}/auth/me", cookie_of(out, erin)).status_code == 401


def test_real_idp_tampered_state(servers):
    _, hub_url = servers
    cookie, cb, _ = start(hub_url, "erin")
    code = parse_qs(urlparse(cb).query)["code"][0]
    r = get(f"{hub_url}/auth/callback", cookie, code=code, state="forged")
    assert r.status_code == 401 and get(f"{hub_url}/auth/me", cookie_of(r, cookie)).status_code == 401


def test_real_idp_replayed_code(servers):
    _, hub_url = servers
    cookie, cb, _ = start(hub_url, "erin")
    old_code = parse_qs(urlparse(cb).query)["code"][0]
    assert get(cb, cookie).status_code == 303
    cookie2, cb2, _ = start(hub_url, "erin")  # fresh state in the session, the used code from the first sign-in
    r = get(f"{hub_url}/auth/callback", cookie2, code=old_code, state=parse_qs(urlparse(cb2).query)["state"][0])
    assert r.status_code == 401 and get(f"{hub_url}/auth/me", cookie_of(r, cookie2)).status_code == 401


def test_healthz(app):
    r = TestClient(app).get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True} and "Content-Security-Policy" in r.headers
