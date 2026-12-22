"""ID token checks with a throwaway RSA key (stdlib only: Miller-Rabin primes, textbook signing)."""
import hashlib
import json
import random

import pytest

from hub.oidc import _SHA256_PREFIX, b64e, verify_id_token


def _prime(bits, rng):
    while True:
        n = rng.getrandbits(bits) | (1 << bits - 1) | 1
        if all(pow(a, n - 1, n) == 1 for a in (2, 3, 5, 7, 11, 13)) and _mr(n, rng):
            return n


def _mr(n, rng, k=20):
    d, r = n - 1, 0
    while d % 2 == 0:
        d, r = d // 2, r + 1
    for _ in range(k):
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


@pytest.fixture(scope="module")
def key():
    rng = random.Random(7)
    e = 65537
    while True:
        p, q = _prime(1024, rng), _prime(1024, rng)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            return p * q, e, pow(e, -1, phi)


def token(key, claims, kid="k1"):
    n, e, d = key
    h = b64e(json.dumps({"alg": "RS256", "kid": kid}).encode())
    p = b64e(json.dumps(claims).encode())
    k = (n.bit_length() + 7) // 8
    em = b"\x00\x01" + b"\xff" * (k - 3 - len(_SHA256_PREFIX) - 32) + b"\x00" + _SHA256_PREFIX + hashlib.sha256(f"{h}.{p}".encode()).digest()
    sig = pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")
    return f"{h}.{p}.{b64e(sig)}"


def test_id_token_checks(key):
    n, e, _ = key
    jwks = {"keys": [{"kty": "RSA", "kid": "k1", "n": b64e(n.to_bytes((n.bit_length() + 7) // 8, "big")), "e": b64e(e.to_bytes(3, "big"))}]}
    good = {"iss": "https://idp.test", "aud": "hub", "exp": 2_000_000_000, "nonce": "N", "sub": "u1", "tid": "acme"}
    check = lambda claims, **kw: verify_id_token(token(key, claims, **kw), jwks, "https://idp.test", "hub", "N", now=1_900_000_000)
    assert check(good)["tid"] == "acme"
    for bad in ({"iss": "https://evil.test"}, {"aud": "other"}, {"exp": 1_000}, {"nonce": "X"}):
        with pytest.raises(ValueError):
            check(good | bad)
    with pytest.raises(ValueError):
        check(good, kid="unknown")
    t = token(key, good)
    h, p, s = t.split(".")
    forged = b64e(json.dumps(good | {"tid": "globex"}).encode())
    with pytest.raises(ValueError, match="signature"):
        verify_id_token(f"{h}.{forged}.{s}", jwks, "https://idp.test", "hub", "N", now=1_900_000_000)


def test_nbf_and_iat_in_future_rejected(key):
    n, e, _ = key
    jwks = {"keys": [{"kty": "RSA", "kid": "k1", "n": b64e(n.to_bytes((n.bit_length() + 7) // 8, "big")), "e": b64e(e.to_bytes(3, "big"))}]}
    good = {"iss": "https://idp.test", "aud": "hub", "exp": 2_000_000_000, "nonce": "N", "sub": "u1",
            "nbf": 1_899_999_000, "iat": 1_899_999_000}
    check = lambda claims: verify_id_token(token(key, claims), jwks, "https://idp.test", "hub", "N", now=1_900_000_000)
    assert check(good)["sub"] == "u1"
    for bad in ({"nbf": 1_900_001_000}, {"iat": 1_900_001_000}, {"nbf": "soon"}):
        with pytest.raises(ValueError):
            check(good | bad)
