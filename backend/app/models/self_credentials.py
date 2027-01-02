"""Inputs of the pages where people issue their own API credentials. No field names an owner."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.admin_credentials import Identifier

DEFAULT_LIFETIME_DAYS = 90
MAX_ACCESS_RULES = 20
# Access keys issued here start with this, so the keys that Afterglow makes for its own
# uploads are never mistaken for them. Keystone and Ceph accept any access string.
WEB_ACCESS_KEY_PREFIX = "agw"

Label = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$")]


class Confirmation(BaseModel):
    """Proof that the person is present. Never part of a log, a record or an answer."""

    model_config = ConfigDict(extra="forbid")
    password: str = Field(default="", max_length=1024, repr=False)
    code: str | None = Field(default=None, max_length=64, repr=False)


class AccessRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    method: Literal["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]
    path: str = Field(min_length=1, max_length=128, pattern=r"^/[^\s\x00-\x1f\x7f?#]*$")


class OwnApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Label
    description: str = Field(default="", max_length=1000)
    role_ids: list[Identifier] = Field(min_length=1, max_length=64)
    expires_at: datetime | None = None
    never_expires: bool = False
    unrestricted: bool = False
    access_rules: list[AccessRule] = Field(default_factory=list, max_length=MAX_ACCESS_RULES)
    confirmation: Confirmation = Field(default_factory=Confirmation, repr=False)

    @field_validator("expires_at")
    @classmethod
    def future_expiry(cls, value):
        if value is not None and (value.tzinfo is None or value <= datetime.now(UTC)):
            raise ValueError("Expiry must be a future timezone-aware timestamp")
        return value

    @model_validator(mode="after")
    def explicit_lifetime(self):
        if self.expires_at is not None and self.never_expires:
            raise ValueError("Choose an expiry or none, not both")
        if self.unrestricted and self.access_rules:
            raise ValueError("Access rules have no effect on an unrestricted choice")
        if self.expires_at is None and not self.never_expires:
            # Leaving the field out never means "for ever".
            self.expires_at = datetime.now(UTC).replace(microsecond=0) + timedelta(days=DEFAULT_LIFETIME_DAYS)
        return self


class AccessKeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Label
    confirmation: Confirmation = Field(default_factory=Confirmation, repr=False)


class IssuingSwitch(BaseModel):
    """Only the kinds that are named change, so two administrators do not undo each other."""

    model_config = ConfigDict(extra="forbid")
    applications: bool | None = None
    access_keys: bool | None = None

    @model_validator(mode="after")
    def names_a_kind(self):
        if self.applications is None and self.access_keys is None:
            raise ValueError("Name at least one kind")
        return self
