from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models import User
from app.services.normalize import (normalize_allergens, normalize_city,
                                    normalize_diet, unknown_allergens)

DEFAULT_BUDGET = 500


class ProfileIn(BaseModel):
    """Used by /api/eval/token and profile updates.
    Every field has a safe default, so a partial body never crashes."""
    diet: str = "veg"                    # the most restrictive diet is the safe default
    # validate_default=True: run the validators below even when the field is missing,
    # so a missing value becomes [] or 500 instead of None.
    allergens: list[str] | None = Field(default=None, validate_default=True)
    city: str = "Bengaluru"
    budget: int | None = Field(default=None, ge=50, le=100_000, validate_default=True)
    address: str | None = Field(default=None, max_length=500)

    @field_validator("diet")
    @classmethod
    def _diet(cls, v: str) -> str:
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def _allergens(cls, v: list[str] | None) -> list[str]:
        return normalize_allergens(v or [])

    @field_validator("city")
    @classmethod
    def _city(cls, v: str) -> str:
        return normalize_city(v)

    @field_validator("budget")
    @classmethod
    def _budget(cls, v: int | None) -> int:
        return DEFAULT_BUDGET if v is None else v


class SignupIn(ProfileIn):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    address: str = Field(min_length=5, max_length=500)  # required for real users


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    token: str
    user_id: int
    expires_at: datetime


class ProfileOut(BaseModel):
    address: str
    city: str
    lat: float
    lng: float
    diet: str
    allergens: list[str]
    unverified_allergens: list[str]  # e.g. "fish": not labelled in the dataset
    default_budget: int


class MeOut(BaseModel):
    user_id: int
    email: str | None
    is_test: bool
    profile: ProfileOut


def me_out(user: User) -> MeOut:
    p = user.profile
    return MeOut(
        user_id=user.id,
        email=user.email,
        is_test=user.is_test,
        profile=ProfileOut(
            address=p.address, city=p.city, lat=p.lat, lng=p.lng, diet=p.diet,
            allergens=p.allergens,
            unverified_allergens=unknown_allergens(p.allergens),
            default_budget=p.default_budget,
        ),
    )