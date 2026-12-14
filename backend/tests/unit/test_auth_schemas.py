import pytest
from pydantic import ValidationError

from app.schemas.auth import RegisterRequest


def test_email_is_normalised_to_lowercase() -> None:
    req = RegisterRequest(email="  Alice@Example.COM ", password="abc12345")
    assert req.email == "alice@example.com"


@pytest.mark.parametrize(
    ("password", "fragment"),
    [
        ("short1", "at least 8"),
        ("x" * 120 + "1234567890", "at most 128"),
        ("onlyletters", "digit"),
        ("1234567890", "letter"),
    ],
)
def test_weak_passwords_rejected(password: str, fragment: str) -> None:
    with pytest.raises(ValidationError, match=fragment):
        RegisterRequest(email="a@example.com", password=password)


def test_password_equal_to_email_rejected() -> None:
    with pytest.raises(ValidationError, match="same as the email"):
        RegisterRequest(email="bob1@example.com", password="BOB1@example.com")


def test_blank_full_name_becomes_none() -> None:
    req = RegisterRequest(email="a@example.com", password="abc12345", full_name="   ")
    assert req.full_name is None


def test_unknown_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        RegisterRequest.model_validate(
            {"email": "a@example.com", "password": "abc12345", "is_active": False}
        )
