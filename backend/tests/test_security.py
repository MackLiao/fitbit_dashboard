import pytest

from app.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)


@pytest.mark.unit
class TestPasswordHashing:
    def test_hash_and_verify(self) -> None:
        pw = "testpassword123"
        hashed = hash_password(pw)
        assert hashed != pw
        assert verify_password(pw, hashed)

    def test_wrong_password_fails(self) -> None:
        hashed = hash_password("correct")
        assert not verify_password("wrong", hashed)

    def test_werkzeug_compatibility(self) -> None:
        """Verify we can check hashes made by werkzeug (used in legacy app)."""
        from werkzeug.security import generate_password_hash

        legacy_hash = generate_password_hash("legacypw")
        assert verify_password("legacypw", legacy_hash)


@pytest.mark.unit
class TestJWT:
    def test_access_token_roundtrip(self) -> None:
        token = create_access_token("testuser", extra={"admin": True})
        payload = decode_token(token)
        assert payload["sub"] == "testuser"
        assert payload["type"] == "access"
        assert payload["admin"] is True

    def test_refresh_token_roundtrip(self) -> None:
        token = create_refresh_token("testuser")
        payload = decode_token(token)
        assert payload["sub"] == "testuser"
        assert payload["type"] == "refresh"

    def test_invalid_token_raises(self) -> None:
        from jose import JWTError

        with pytest.raises(JWTError):
            decode_token("invalid.token.here")
