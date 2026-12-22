"""OIDC sign-in: authorization code flow with PKCE. ID token checked for issuer, audience, expiry, nonce and an
RS256 signature against the IdP's JWKS. RSA verify is stdlib (PKCS#1 v1.5 compares the whole encoded block,
no parsing), so no JWT library is needed.

ponytail: RS256 only. Add ES256 (or pull in pyjwt[crypto]) if an IdP signs with anything else.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import urlencode

import httpx

_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
ROLES = ("admin", "analyst", "read_only")


def b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def rs256_ok(message: bytes, sig: bytes, n: int, e: int) -> bool:
    k = (n.bit_length() + 7) // 8
    if len(sig) != k or k < 256:  # 2048-bit keys or bigger
        return False
    em = pow(int.from_bytes(sig, "big"), e, n).to_bytes(k, "big")
    want = b"\x00\x01" + b"\xff" * (k - 3 - len(_SHA256_PREFIX) - 32) + b"\x00" + _SHA256_PREFIX + hashlib.sha256(message).digest()
    return hmac.compare_digest(em, want)


def verify_id_token(token: str, jwks: dict, issuer: str, client_id: str, nonce: str, now: float | None = None) -> dict:
    """Claims of a valid ID token. Raises ValueError otherwise."""
    try:
        h64, p64, s64 = token.split(".")
        header, claims = json.loads(b64d(h64)), json.loads(b64d(p64))
    except Exception:
        raise ValueError("malformed token") from None
    if header.get("alg") != "RS256":
        raise ValueError("unsupported alg")
    keys = [k for k in jwks.get("keys", []) if k.get("kty") == "RSA" and k.get("kid") == header.get("kid")]
    if not keys or not rs256_ok(f"{h64}.{p64}".encode(), b64d(s64),
                                int.from_bytes(b64d(keys[0]["n"]), "big"), int.from_bytes(b64d(keys[0]["e"]), "big")):
        raise ValueError("bad signature")
    aud = claims.get("aud")
    auds = aud if isinstance(aud, list) else [aud]
    now = time.time() if now is None else now
    if claims.get("iss") != issuer:
        raise ValueError("wrong issuer")
    if client_id not in auds or (len(auds) > 1 and claims.get("azp") != client_id):
        raise ValueError("wrong audience")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < now - 60:
        raise ValueError("expired")
    for c in ("nbf", "iat"):
        if c in claims and (not isinstance(claims[c], (int, float)) or claims[c] > now + 60):
            raise ValueError(f"{c} in the future")
    if not nonce or not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise ValueError("wrong nonce")
    return claims


def pick_role(roles) -> str:
    """First of admin, analyst, read_only in the roles claim, matched exactly; a lone string counts as one role."""
    roles = [roles] if isinstance(roles, str) else roles if isinstance(roles, list) else []
    return next((x for x in ROLES if x in roles), "read_only")


class OIDC:
    def __init__(self, issuer: str, client_id: str, client_secret: str, tenant_claim: str, redirect_uri: str | None):
        if not tenant_claim:
            raise RuntimeError("OIDC_TENANT_CLAIM must name the claim that holds the client (tenant).")
        self.issuer, self.client_id, self.client_secret = issuer.rstrip("/"), client_id, client_secret
        self.tenant_claim, self.redirect_uri, self._conf = tenant_claim, redirect_uri, None

    def conf(self) -> dict:
        if self._conf is None:  # ponytail: discovery and JWKS cached for the process life; refetch on key rotation
            c = httpx.get(f"{self.issuer}/.well-known/openid-configuration", timeout=5).raise_for_status().json()
            if str(c.get("issuer", "")).rstrip("/") != self.issuer:
                raise ValueError("discovery issuer does not match OIDC_ISSUER")
            c["jwks"] = httpx.get(c["jwks_uri"], timeout=5).raise_for_status().json()
            self._conf = c
        return self._conf

    def login_url(self, session: dict, redirect_uri: str) -> str:
        verifier, state, nonce = secrets.token_urlsafe(48), secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        session["oidc"] = {"verifier": verifier, "state": state, "nonce": nonce, "redirect_uri": redirect_uri}
        q = {"response_type": "code", "client_id": self.client_id, "redirect_uri": redirect_uri,
             "scope": "openid profile email", "state": state, "nonce": nonce,
             "code_challenge": b64e(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"}
        return f"{self.conf()['authorization_endpoint']}?{urlencode(q)}"

    def callback(self, session: dict, code: str, state: str) -> dict:
        """{"user","tenant","role","uid"} for a good callback; uid is the issuer and sub. Raises ValueError otherwise."""
        pending = session.pop("oidc", None)
        if not pending or not code or not hmac.compare_digest(state or "", pending["state"]):
            raise ValueError("state mismatch")
        c = self.conf()
        r = httpx.post(c["token_endpoint"], timeout=5, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": pending["redirect_uri"],
            "client_id": self.client_id, "client_secret": self.client_secret, "code_verifier": pending["verifier"]})
        if r.status_code != 200 or "id_token" not in r.json():
            raise ValueError("token exchange failed")
        claims = verify_id_token(r.json()["id_token"], c["jwks"], c["issuer"], self.client_id, pending["nonce"])
        tenant = claims.get(self.tenant_claim)
        if not tenant or not isinstance(tenant, str):
            raise ValueError("no tenant claim")
        role = pick_role(claims.get("roles"))
        user = claims.get("preferred_username") or claims.get("email") or claims["sub"]
        return {"user": str(user), "tenant": tenant, "role": role, "uid": f"{c['issuer']}|{claims['sub']}"}
