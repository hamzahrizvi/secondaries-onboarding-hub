"""A tiny local OIDC provider for tests: discovery, JWKS, auto-approving /authorize, /token with PKCE.
Signs RS256 ID tokens with a stdlib-generated RSA key. Test-only; not part of the app."""
from __future__ import annotations

import hashlib
import json
import random
import secrets
import time
from urllib.parse import urlencode

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from hub.oidc import _SHA256_PREFIX, b64e


def _probable_prime(n: int, rng: random.Random) -> bool:
    if any(n % p == 0 for p in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)):
        return False
    d, r = n - 1, 0
    while d % 2 == 0:
        d, r = d // 2, r + 1
    for _ in range(20):
        x = pow(rng.randrange(2, n - 1), d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def rsa_key(seed: int = 7, bits: int = 2048) -> tuple[int, int, int]:
    """(n, e, d). Deterministic for a seed so tests are repeatable. Never use for anything real."""
    rng, e = random.Random(seed), 65537
    def prime():
        while True:
            n = rng.getrandbits(bits // 2) | (1 << bits // 2 - 1) | 1
            if _probable_prime(n, rng):
                return n
    while True:
        p, q = prime(), prime()
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            return p * q, e, pow(e, -1, phi)


def jwk(key, kid="k1") -> dict:
    n, e, _ = key
    return {"kty": "RSA", "kid": kid, "alg": "RS256", "use": "sig",
            "n": b64e(n.to_bytes((n.bit_length() + 7) // 8, "big")), "e": b64e(e.to_bytes(3, "big"))}


def sign(key, claims: dict, kid="k1") -> str:
    n, _, d = key
    h = b64e(json.dumps({"alg": "RS256", "kid": kid, "typ": "JWT"}).encode())
    p = b64e(json.dumps(claims).encode())
    k = (n.bit_length() + 7) // 8
    em = (b"\x00\x01" + b"\xff" * (k - 3 - len(_SHA256_PREFIX) - 32) + b"\x00" + _SHA256_PREFIX
          + hashlib.sha256(f"{h}.{p}".encode()).digest())
    return f"{h}.{p}.{b64e(pow(int.from_bytes(em, 'big'), d, n).to_bytes(k, 'big'))}"


class MockIdP:
    def __init__(self, key, client_id="hub", client_secret="s3cret"):
        self.key, self.client_id, self.client_secret = key, client_id, client_secret
        self.base = ""  # set once the server has a port
        self.claims = {"sub": "u-1", "preferred_username": "erin", "tid": "acme", "roles": ["analyst"]}
        self.nonce_override = None  # set to send a wrong nonce
        self.codes: dict[str, dict] = {}
        self.app = self._build()

    def _build(self) -> FastAPI:
        app = FastAPI()

        @app.get("/.well-known/openid-configuration")
        def discovery():
            return {"issuer": self.base, "authorization_endpoint": f"{self.base}/authorize",
                    "token_endpoint": f"{self.base}/token", "jwks_uri": f"{self.base}/jwks",
                    "response_types_supported": ["code"], "id_token_signing_alg_values_supported": ["RS256"]}

        @app.get("/jwks")
        def jwks():
            return {"keys": [jwk(self.key)]}

        @app.get("/authorize")
        def authorize(request: Request):
            q = request.query_params
            if q.get("client_id") != self.client_id or q.get("response_type") != "code" \
                    or q.get("code_challenge_method") != "S256" or not q.get("code_challenge"):
                raise HTTPException(400, "bad authorize request")
            code = secrets.token_urlsafe(16)
            self.codes[code] = {"redirect_uri": q["redirect_uri"], "challenge": q["code_challenge"], "nonce": q.get("nonce")}
            return RedirectResponse(f"{q['redirect_uri']}?{urlencode({'code': code, 'state': q.get('state', '')})}", 302)

        @app.post("/token")
        def token(grant_type: str = Form(), code: str = Form(), redirect_uri: str = Form(), client_id: str = Form(),
                  client_secret: str = Form(), code_verifier: str = Form()):
            c = self.codes.pop(code, None)  # single use: a replayed code is refused
            if (grant_type != "authorization_code" or c is None or c["redirect_uri"] != redirect_uri
                    or client_id != self.client_id or client_secret != self.client_secret
                    or b64e(hashlib.sha256(code_verifier.encode()).digest()) != c["challenge"]):
                raise HTTPException(400, "invalid_grant")
            now = int(time.time())
            claims = {"iss": self.base, "aud": self.client_id, "iat": now, "exp": now + 300,
                      "nonce": self.nonce_override or c["nonce"], **self.claims}
            return {"access_token": "unused", "token_type": "Bearer", "id_token": sign(self.key, claims)}

        return app
