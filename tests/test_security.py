from app.common.security import create_access_token, decode_access_token, hash_password, verify_password


def test_hash_and_verify_password() -> None:
    hashed = hash_password("TopSecret123")
    assert hashed != "TopSecret123"
    assert verify_password("TopSecret123", hashed)
    assert not verify_password("WrongPass", hashed)


def test_token_round_trip() -> None:
    token = create_access_token("42", "teacher", expires_minutes=5)
    payload = decode_access_token(token)
    assert payload["sub"] == "42"
    assert payload["role"] == "teacher"
