import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import Settings
from app.core.security import (
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)


def test_password_hash_is_argon2_and_verifies() -> None:
    hashed = hash_password("s3cret-pass")
    assert hashed != "s3cret-pass"
    assert hashed.startswith("$argon2id$")
    assert verify_password("s3cret-pass", hashed)
    assert not verify_password("wrong-pass1", hashed)


def test_verify_password_handles_garbage_hash() -> None:
    assert not verify_password("anything1", "not-a-hash")


def test_access_token_roundtrip(settings: Settings) -> None:
    user_id = uuid.uuid4()
    token = create_access_token(user_id, settings)
    assert token.expires_in == settings.ACCESS_TOKEN_MINUTES * 60
    assert decode_access_token(token.token, settings) == user_id

    claims = jwt.decode(
        token.token, settings.JWT_SECRET.get_secret_value(), algorithms=[settings.JWT_ALG]
    )
    assert claims["type"] == "access"
    assert claims["sub"] == str(user_id)
    assert claims["exp"] - claims["iat"] == settings.ACCESS_TOKEN_MINUTES * 60
    assert claims["jti"]


def test_expired_access_token_rejected(settings: Settings) -> None:
    past = datetime.now(UTC) - timedelta(hours=1)
    token = create_access_token(uuid.uuid4(), settings, now=past)
    with pytest.raises(InvalidTokenError, match="expired"):
        decode_access_token(token.token, settings)


def test_token_with_wrong_type_rejected(settings: Settings) -> None:
    now = datetime.now(UTC)
    forged = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "type": "refresh",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
            "jti": "x",
        },
        settings.JWT_SECRET.get_secret_value(),
        algorithm=settings.JWT_ALG,
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(forged, settings)


def test_token_signed_with_other_key_rejected(settings: Settings) -> None:
    other = settings.model_copy(update={"JWT_SECRET": settings.JWT_SECRET.__class__("x" * 40)})
    token = create_access_token(uuid.uuid4(), other)
    with pytest.raises(InvalidTokenError):
        decode_access_token(token.token, settings)


def test_alg_none_rejected(settings: Settings) -> None:
    now = datetime.now(UTC)
    unsigned = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "type": "access",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
            "jti": "x",
        },
        key="",
        algorithm="none",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(unsigned, settings)


def test_refresh_tokens_are_random_and_hashed() -> None:
    a, b = generate_refresh_token(), generate_refresh_token()
    assert a != b
    assert len(a) >= 80  # 64 random bytes, base64url-encoded
    digest = hash_refresh_token(a)
    assert len(digest) == 64 and digest != a
    assert hash_refresh_token(a) == digest
