"""SSO end to end over real HTTP: hub /auth/login -> mock IdP /authorize -> hub /auth/callback -> /auth/me.
Both servers run on localhost ports. Redirects and the session cookie are followed by hand (the cookie is
Secure, which a browser sends to localhost but httpx's cookie jar will not send over http)."""
import re
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from conftest import live_server
from hub.main import create_app
from mock_idp import MockIdP, rsa_key


@pytest.fixture(scope="module")
def key():
    return rsa_key(seed=11)


@pytest.fixture
def sso(tmp_path, monkeypatch, key):
    idp = MockIdP(key)
    with live_server(idp.app) as idp_url:
        idp.base = idp_url
        for k, v in {"OIDC_ISSUER": idp_url, "OIDC_CLIENT_ID": "hub", "OIDC_CLIENT_SECRET": "s3cret",
                     "OIDC_TENANT_CLAIM": "tid", "HUB_SESSION_SECRET": "x" * 32}.items():
            monkeypatch.setenv(k, v)
        monkeypatch.delenv("OIDC_REDIRECT_URI", raising=False)
        hub = create_app(str(tmp_path / "hub.db"))
        with live_server(hub) as hub_url:
            yield idp, hub, hub_url


def cookie_of(r, old=None):
    m = [re.match(r"session=([^;]*)", h) for h in r.headers.get_list("set-cookie")]
    return next((x.group(1) for x in m if x), old)


def get(url, cookie=None, **params):
    return httpx.get(url, params=params or None, headers={"Cookie": f"session={cookie}"} if cookie else {}, timeout=10)


def start_login(hub_url):
    """Hub /auth/login, then the IdP's /authorize. Returns (cookie, callback URL with code and state)."""
    r = get(f"{hub_url}/auth/login")
    assert r.status_code in (302, 303, 307), r.text
    cookie = cookie_of(r)
    r2 = get(r.headers["location"])
    assert r2.status_code == 302, r2.text
    return cookie, r2.headers["location"]


def finish(callback_url, cookie):
    r = get(callback_url, cookie)
    return r, cookie_of(r, cookie)


def test_sso_login_end_to_end(sso):
    idp, hub, hub_url = sso
    cookie, cb = start_login(hub_url)
    assert cb.startswith(f"{hub_url}/auth/callback?")
    r, cookie = finish(cb, cookie)
    assert r.status_code == 303 and r.headers["location"] == "/"
    me = get(f"{hub_url}/auth/me", cookie)
    assert me.json() == {"user": "erin", "tenant": "acme", "role": "analyst"}
    assert get(f"{hub_url}/api/positions", cookie).status_code == 200
    audit = get(f"{hub_url}/api/audit", cookie).json()
    assert audit[-1]["type"] == "login" and audit[-1]["payload"] == {"method": "oidc", "role": "analyst"}
    assert "secure" in r.headers["set-cookie"].lower()


def test_sso_roles_and_tenant_from_claims(sso):
    idp, hub, hub_url = sso
    idp.claims |= {"tid": "globex", "roles": "admin", "preferred_username": "max"}
    cookie, cb = start_login(hub_url)
    _, cookie = finish(cb, cookie)
    assert get(f"{hub_url}/auth/me", cookie).json() == {"user": "max", "tenant": "globex", "role": "admin"}


def test_sso_wrong_state(sso):
    _, _, hub_url = sso
    cookie, cb = start_login(hub_url)
    code = parse_qs(urlparse(cb).query)["code"][0]
    r, cookie = finish(f"{hub_url}/auth/callback?code={code}&state=forged", cookie)
    assert r.status_code == 401 and get(f"{hub_url}/auth/me", cookie).status_code == 401


def test_sso_replayed_code(sso):
    _, _, hub_url = sso
    cookie, cb = start_login(hub_url)
    old_code = parse_qs(urlparse(cb).query)["code"][0]
    assert finish(cb, cookie)[0].status_code == 303
    cookie2, cb2 = start_login(hub_url)  # fresh state in the session, old code from the first login
    state2 = parse_qs(urlparse(cb2).query)["state"][0]
    r, cookie2 = finish(f"{hub_url}/auth/callback?code={old_code}&state={state2}", cookie2)
    assert r.status_code == 401 and get(f"{hub_url}/auth/me", cookie2).status_code == 401


def test_sso_wrong_nonce(sso):
    idp, _, hub_url = sso
    idp.nonce_override = "not-the-one-we-sent"
    cookie, cb = start_login(hub_url)
    r, cookie = finish(cb, cookie)
    assert r.status_code == 401 and get(f"{hub_url}/auth/me", cookie).status_code == 401


def test_sso_missing_tenant_claim(sso):
    idp, _, hub_url = sso
    del idp.claims["tid"]
    cookie, cb = start_login(hub_url)
    r, cookie = finish(cb, cookie)
    assert r.status_code == 401 and get(f"{hub_url}/auth/me", cookie).status_code == 401


def test_mock_idp_checks_pkce(sso):
    idp, _, hub_url = sso
    _, cb = start_login(hub_url)
    code = parse_qs(urlparse(cb).query)["code"][0]
    r = httpx.post(f"{idp.base}/token", data={"grant_type": "authorization_code", "code": code,
                   "redirect_uri": f"{hub_url}/auth/callback", "client_id": "hub", "client_secret": "s3cret",
                   "code_verifier": "wrong"})
    assert r.status_code == 400


def test_dev_login_absent_when_sso_on(sso):
    _, _, hub_url = sso
    assert httpx.post(f"{hub_url}/auth/dev-login", json={"user": "a", "tenant": "t", "role": "admin"}).status_code == 404
    assert get(f"{hub_url}/auth/config").json() == {"dev_login": False, "sso": True}
