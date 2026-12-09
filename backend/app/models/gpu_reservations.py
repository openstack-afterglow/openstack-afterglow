"""Public contracts for project-scoped scheduled GPU instance reservations."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.instance_usage import aware_timestamp
from app.services.instance_names import normalize_requested_instance_name

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
_REVISION = re.compile(r"^[0-9a-f]{32}$")
MAX_RESERVATION_DURATION = timedelta(hours=48)
MAX_RESERVATION_HORIZON = timedelta(days=14)
MAX_OPEN_RESERVATIONS_PER_USER = 6


def _identifier(value: str, field: str) -> str:
    value = value.strip()
    if not _ID.fullmatch(value):
        raise ValueError(f"{field} is invalid")
    return value


class GpuReservationInstanceRequest(BaseModel):
    """Allow-listed, non-secret VM fields persisted until scheduled creation."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    name: str | None = None
    image_id: str
    flavor_id: str
    network_id: str | None = None
    key_name: str | None = None
    github_username: str | None = None
    availability_zone: str | None = None
    security_groups: list[str] = Field(default_factory=list, max_length=8)
    boot_volume_size_gb: int | None = Field(default=None, ge=1, le=16384)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        return normalize_requested_instance_name(value) if value is not None else None

    @field_validator("image_id", "flavor_id")
    @classmethod
    def validate_required_ids(cls, value: str, info) -> str:
        return _identifier(value, info.field_name)

    @field_validator("network_id", "key_name", "availability_zone")
    @classmethod
    def validate_optional_ids(cls, value: str | None, info) -> str | None:
        return _identifier(value, info.field_name) if value is not None else None

    @field_validator("security_groups")
    @classmethod
    def validate_security_groups(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("security_groups must not contain duplicates")
        return [_identifier(value, "security_group") for value in values]

    @field_validator("github_username")
    @classmethod
    def validate_github_username(cls, value: str | None) -> str | None:
        if value is None:
            return None
        from app.services.github_ssh import normalize_github_username

        return normalize_github_username(value)

    @model_validator(mode="after")
    def require_access_path(self) -> GpuReservationInstanceRequest:
        if self.key_name and self.github_username:
            raise ValueError("key_name and github_username cannot be used together")
        if not self.key_name and not self.github_username:
            raise ValueError("A key_name or verified github_username is required")
        return self


class CreateGpuReservationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    reservation_id: UUID = Field(default_factory=uuid4)

    starts_at: AwareDatetime
    ends_at: AwareDatetime
    instance: GpuReservationInstanceRequest

    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def normalize_times(cls, value) -> datetime:
        return aware_timestamp(value).replace(microsecond=0)

    @model_validator(mode="after")
    def validate_window(self) -> CreateGpuReservationRequest:
        start = self.starts_at.astimezone(UTC)
        end = self.ends_at.astimezone(UTC)
        if end <= start:
            raise ValueError("ends_at must be after starts_at")
        if end - start > MAX_RESERVATION_DURATION:
            raise ValueError("GPU reservations cannot exceed 48 hours")
        return self


class UpdateGpuReservationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    revision: str
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    instance: GpuReservationInstanceRequest

    @field_validator("revision")
    @classmethod
    def validate_revision(cls, value: str) -> str:
        if not _REVISION.fullmatch(value):
            raise ValueError("revision is invalid")
        return value

    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def normalize_times(cls, value) -> datetime:
        return aware_timestamp(value).replace(microsecond=0)

    @model_validator(mode="after")
    def validate_window(self) -> UpdateGpuReservationRequest:
        start = self.starts_at.astimezone(UTC)
        end = self.ends_at.astimezone(UTC)
        if end <= start:
            raise ValueError("ends_at must be after starts_at")
        if end - start > MAX_RESERVATION_DURATION:
            raise ValueError("GPU reservations cannot exceed 48 hours")
        return self


_PUBLIC_KEY = re.compile(
    r"^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh\.com)"
    r" ([A-Za-z0-9+/]{16,1000}={0,2})(?: [^\r\n]{0,128})?$"
)


def normalize_ssh_public_key(value: str) -> str:
    """Return ``<type> <base64>`` only; authorized_keys options and comments never pass through."""
    match = _PUBLIC_KEY.fullmatch(value.strip())
    if match is None:
        raise ValueError("ssh_public_key must be a single OpenSSH public key line")
    normalized = f"{match.group(1)} {match.group(2)}"
    if len(normalized) > 1024:
        raise ValueError("ssh_public_key is too long")
    return normalized


class GpuReservationMode(StrEnum):
    ON_DEMAND = "on_demand"
    RESIDENT = "resident"


class UpdateGpuReservationSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: GpuReservationMode


class GpuResidentInstanceRequest(BaseModel):
    """Non-secret VM shape for one always-on pooled GPU instance."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    resident_id: UUID = Field(default_factory=uuid4)
    name: str
    image_id: str
    flavor_id: str
    network_id: str | None = None
    availability_zone: str | None = None
    security_groups: list[str] = Field(default_factory=list, max_length=8)
    boot_volume_size_gb: int | None = Field(default=None, ge=1, le=16384)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = normalize_requested_instance_name(value)
        if not normalized:
            raise ValueError("name is required")
        return normalized

    @field_validator("image_id", "flavor_id")
    @classmethod
    def validate_required_ids(cls, value: str, info) -> str:
        return _identifier(value, info.field_name)

    @field_validator("network_id", "availability_zone")
    @classmethod
    def validate_optional_ids(cls, value: str | None, info) -> str | None:
        return _identifier(value, info.field_name) if value is not None else None

    @field_validator("security_groups")
    @classmethod
    def validate_security_groups(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("security_groups must not contain duplicates")
        return [_identifier(value, "security_group") for value in values]


class ResidentAccessKey(BaseModel):
    """SSH identity for a pooled VM: an existing Nova key pair name or a pasted public key."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    key_name: str | None = None
    ssh_public_key: str | None = None

    @field_validator("key_name")
    @classmethod
    def validate_key_name(cls, value: str | None) -> str | None:
        return _identifier(value, "key_name") if value is not None else None

    @field_validator("ssh_public_key")
    @classmethod
    def validate_public_key(cls, value: str | None) -> str | None:
        return normalize_ssh_public_key(value) if value is not None else None

    @model_validator(mode="after")
    def require_one_key(self) -> ResidentAccessKey:
        if bool(self.key_name) == bool(self.ssh_public_key):
            raise ValueError("Provide exactly one of key_name or ssh_public_key")
        return self


def _validate_resident_window(start: datetime, end: datetime) -> None:
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    if end <= start:
        raise ValueError("ends_at must be after starts_at")
    if end - start > MAX_RESERVATION_DURATION:
        raise ValueError("GPU reservations cannot exceed 48 hours")


class CreateResidentReservationRequest(ResidentAccessKey):
    reservation_id: UUID = Field(default_factory=uuid4)
    resident_id: UUID
    starts_at: AwareDatetime
    ends_at: AwareDatetime

    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def normalize_times(cls, value) -> datetime:
        return aware_timestamp(value).replace(microsecond=0)

    @model_validator(mode="after")
    def validate_window(self) -> CreateResidentReservationRequest:
        _validate_resident_window(self.starts_at, self.ends_at)
        return self


class UpdateResidentReservationRequest(ResidentAccessKey):
    revision: str
    starts_at: AwareDatetime
    ends_at: AwareDatetime

    @field_validator("revision")
    @classmethod
    def validate_revision(cls, value: str) -> str:
        if not _REVISION.fullmatch(value):
            raise ValueError("revision is invalid")
        return value

    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def normalize_times(cls, value) -> datetime:
        return aware_timestamp(value).replace(microsecond=0)

    @model_validator(mode="after")
    def validate_window(self) -> UpdateResidentReservationRequest:
        _validate_resident_window(self.starts_at, self.ends_at)
        return self
