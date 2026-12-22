"""ID token checks with a throwaway RSA key (stdlib only: Miller-Rabin primes, textbook signing)."""
import json

import pytest

from hub.oidc import b64e, verify_id_token
from mock_idp import jwk, rsa_key, sign


@pytest.fixture(scope="module")
def key():
    return rsa_key()


def token(key, claims, kid="k1"):
    return sign(key, claims, kid=kid)


def test_id_token_checks(key):
    jwks = {"keys": [jwk(key)]}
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
    jwks = {"keys": [jwk(key)]}
    good = {"iss": "https://idp.test", "aud": "hub", "exp": 2_000_000_000, "nonce": "N", "sub": "u1",
            "nbf": 1_899_999_000, "iat": 1_899_999_000}
    check = lambda claims: verify_id_token(token(key, claims), jwks, "https://idp.test", "hub", "N", now=1_900_000_000)
    assert check(good)["sub"] == "u1"
    for bad in ({"nbf": 1_900_001_000}, {"iat": 1_900_001_000}, {"nbf": "soon"}):
        with pytest.raises(ValueError):
            check(good | bad)
