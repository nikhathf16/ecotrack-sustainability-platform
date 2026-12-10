import re
from datetime import datetime
from typing import Literal
from uuid import UUID

import pycountry
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


HouseholdRole = Literal["owner", "administrator", "member"]
InvitationRole = Literal["administrator", "member"]
InvitationStatus = Literal["pending", "accepted", "rejected", "revoked", "expired"]


class HouseholdCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=100)
    region: str | None = Field(default=None, max_length=100)
    country_code: str | None = None

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("name")
    @classmethod
    def reject_blank_name(cls, value: str) -> str:
        if not value:
            raise ValueError("Household name must not be blank")
        return value

    @field_validator("region", mode="before")
    @classmethod
    def trim_region(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("country_code")
    @classmethod
    def validate_country_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not re.fullmatch(r"[A-Za-z]{2}", normalized):
            raise ValueError("Country code must be a valid ISO 3166-1 alpha-2 code")
        normalized = normalized.upper()
        if pycountry.countries.get(alpha_2=normalized) is None:
            raise ValueError("Country code must be a valid ISO 3166-1 alpha-2 code")
        return normalized


class HouseholdUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=100)
    region: str | None = Field(default=None, max_length=100)
    country_code: str | None = None

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("name")
    @classmethod
    def reject_blank_name(cls, value: str | None) -> str | None:
        if value is not None and not value:
            raise ValueError("Household name must not be blank")
        return value

    @field_validator("region", mode="before")
    @classmethod
    def trim_region(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("country_code")
    @classmethod
    def validate_country_code(cls, value: str | None) -> str | None:
        return HouseholdCreate.validate_country_code(value)


class HouseholdRead(BaseModel):
    id: UUID
    name: str
    region: str | None
    country_code: str | None
    is_active: bool
    current_user_role: HouseholdRole
    created_at: datetime
    updated_at: datetime


class MembershipRead(BaseModel):
    id: UUID
    user_id: UUID
    full_name: str
    role: HouseholdRole
    status: Literal["active"]
    joined_at: datetime


class MembershipUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: InvitationRole


class InvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: InvitationRole = "member"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class InvitationRead(BaseModel):
    id: UUID
    household_id: UUID
    invited_user_id: UUID
    invited_by_user_id: UUID
    role: InvitationRole
    status: InvitationStatus
    stored_status: InvitationStatus
    expires_at: datetime
    accepted_at: datetime | None
    rejected_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    updated_at: datetime


class OwnershipTransferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_membership_id: UUID
