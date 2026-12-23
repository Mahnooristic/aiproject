"""Security primitives (no database)."""
import jwt
import pytest

from app.core import clock
from app.core.security import (
    TokenError, create_access_token, decode_access_token, hash_code, hash_password, new_code, new_refresh_token,
    sha256, verify_password,
)

from ..conftest import make_settings


def test_argon2id_hash_and_verify():
    h = hash_password("Timetable2026")
    assert h.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
    assert verify_password("Timetable2026", h) and not verify_password("timetable2026", h)
    assert hash_password("Timetable2026") != h  # salted
    assert verify_password("anything", None) is False  # unknown user path


def test_access_token_round_trip_and_expiry():
    s = make_settings()
    clock.reset()
    tok, ttl = create_access_token(s, "u1", "student", 3)
    c = decode_access_token(s, tok)
    assert (c.user_id, c.role, c.token_version, ttl) == ("u1", "student", 3, 900)
    clock.advance(899)
    decode_access_token(s, tok)
    clock.advance(1)
    with pytest.raises(TokenError) as e:
        decode_access_token(s, tok)
    assert e.value.code == "token_expired"
    clock.reset()


def test_tokens_from_another_secret_or_issuer_rejected():
    s, other = make_settings(), make_settings()
    tok, _ = create_access_token(other, "u1", "student", 0)
    with pytest.raises(TokenError):
        decode_access_token(s, tok)
    claims = jwt.decode(create_access_token(s, "u1", "student", 0)[0], options={"verify_signature": False})
    for bad in ({"iss": "evil"}, {"role": "admin"}, {"type": "refresh"}):
        with pytest.raises(TokenError):
            decode_access_token(s, jwt.encode({**claims, **bad}, s.jwt_secret, algorithm="HS256"))


def test_refresh_tokens_and_codes():
    t, h = new_refresh_token()
    assert len(t) >= 64 and h == sha256(t) and len(h) == 64
    assert len({new_refresh_token()[0] for _ in range(500)}) == 500
    codes = [new_code() for _ in range(2000)]
    assert all(len(c) == 6 and c.isdigit() for c in codes) and len(set(codes)) > 1500
    s = make_settings()
    assert hash_code(s, "verify", "u1", "123456") != hash_code(s, "reset", "u1", "123456")  # purpose-bound
    assert hash_code(s, "verify", "u1", "123456") != hash_code(s, "verify", "u2", "123456")  # account-bound
    assert hash_code(s, "verify", "u1", "123456") != hash_code(make_settings(), "verify", "u1", "123456")  # peppered


def test_token_from_the_future_rejected():
    s = make_settings()
    clock.reset()
    clock.advance(3600)
    tok, _ = create_access_token(s, "u1", "student", 0)  # issued "one hour ahead"
    clock.reset()
    with pytest.raises(TokenError) as e:
        decode_access_token(s, tok)
    assert e.value.code == "invalid_token"
