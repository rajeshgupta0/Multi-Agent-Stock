"""Request/response models for authentication and the current user."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
FULL_NAME_MAX_LENGTH = 200

_HAS_LETTER = re.compile(r"[^\W\d_]")  # any Unicode letter
_HAS_DIGIT = re.compile(r"\d")


def _normalise_email(value: str) -> str:
    return value.strip().lower()


def _check_password_strength(password: str) -> str:
    if not _HAS_LETTER.search(password):
        raise ValueError("Password must contain at least one letter")
    if not _HAS_DIGIT.search(password):
        raise ValueError("Password must contain at least one digit")
    return password


def _clean_full_name(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


Password = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Password
    full_name: str | None = Field(default=None, max_length=FULL_NAME_MAX_LENGTH)

    _email = field_validator("email")(_normalise_email)
    _password = field_validator("password")(_check_password_strength)
    _full_name = field_validator("full_name")(_clean_full_name)

    @model_validator(mode="after")
    def _password_not_email(self) -> Self:
        if self.password.strip().lower() == self.email:
            raise ValueError("Password must not be the same as the email address")
        return self


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)

    _email = field_validator("email")(_normalise_email)


class UpdateMeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, max_length=FULL_NAME_MAX_LENGTH)

    _full_name = field_validator("full_name")(_clean_full_name)


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)
    new_password: str = Password

    _new_password = field_validator("new_password")(_check_password_strength)


class DeleteAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    email: str
    full_name: str | None
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None


class UserResponse(BaseModel):
    user: UserOut


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 (not a secret)
    expires_in: int
    user: UserOut
