"""Public contracts for project-scoped scheduled GPU instance reservations."""

from __future__ import annotations

import base64
import hashlib
import re
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from app.models.instance_usage import aware_timestamp
from app.services.instance_names import normalize_requested_instance_name
from app.services.ssh_access import normalize_github_username

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
_REVISION = re.compile(r"^[0-9a-f]{32}$")
MAX_RESERVATION_DURATION = timedelta(hours=48)
MAX_RESERVATION_HORIZON = timedelta(days=14)
# Bookings start and end on the quarter hour; this is also the shortest one. Every UTC offset in use is a
# multiple of it, so a quarter hour in UTC is one on the local clock too.
RESERVATION_STEP = timedelta(minutes=15)
STARTS_AT_DESCRIPTION = "Start with a UTC offset, on a quarter hour (minute 00, 15, 30 or 45; seconds 0)."
ENDS_AT_DESCRIPTION = (
    "End with a UTC offset, on a quarter hour; at least 15 minutes and at most 48 hours after the start. "
    "A booking may start exactly when another one ends."
)


def floor_to_step(value: datetime) -> datetime:
    """The last quarter hour at or before ``value``; naive values are UTC, as stored."""
    aware = value if value.tzinfo else value.replace(tzinfo=UTC)
    over = (aware - datetime(2000, 1, 1, tzinfo=UTC)) % RESERVATION_STEP
    return value - over


def on_step(value: datetime) -> bool:
    return floor_to_step(value) == value


# Nova accepts letters, digits, spaces and "-_.@" in key pair names (e.g. "termius by jung").
_KEYPAIR_NAME = re.compile(r"^[A-Za-z0-9_.@-](?:[A-Za-z0-9_.@ -]{0,253}[A-Za-z0-9_.@-])?$")


def _keypair_name(value: str) -> str:
    value = value.strip()
    if not _KEYPAIR_NAME.fullmatch(value):
        raise ValueError("key_name is invalid")
    return value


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

    @field_validator("network_id", "availability_zone")
    @classmethod
    def validate_optional_ids(cls, value: str | None, info) -> str | None:
        return _identifier(value, info.field_name) if value is not None else None

    @field_validator("key_name")
    @classmethod
    def validate_key_name(cls, value: str | None) -> str | None:
        return _keypair_name(value) if value is not None else None

    @field_validator("security_groups")
    @classmethod
    def validate_security_groups(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("security_groups must not contain duplicates")
        return [_identifier(value, "security_group") for value in values]

    @field_validator("github_username")
    @classmethod
    def validate_github_username(cls, value: str | None) -> str | None:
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

    starts_at: AwareDatetime = Field(description=STARTS_AT_DESCRIPTION)
    ends_at: AwareDatetime = Field(description=ENDS_AT_DESCRIPTION)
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


class ExtendGpuReservationRequest(BaseModel):
    """The new end, not a duration: a repeated request after a lost reply changes nothing more."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    ends_at: AwareDatetime = Field(description=ENDS_AT_DESCRIPTION)

    @field_validator("ends_at", mode="before")
    @classmethod
    def normalize_end(cls, value) -> datetime:
        return aware_timestamp(value).replace(microsecond=0)


class UpdateGpuReservationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    revision: str
    starts_at: AwareDatetime = Field(description=STARTS_AT_DESCRIPTION)
    ends_at: AwareDatetime = Field(description=ENDS_AT_DESCRIPTION)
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


def normalize_ssh_public_keys(value: str) -> str:
    """Normalize one key per line; at least one, each ended by a newline."""
    return "".join(normalize_ssh_public_key(line) + "\n" for line in value.splitlines() or [""])


_KEY_ID = re.compile(r"^[0-9a-f]{64}$")
MAX_SSH_KEYS_PER_USER = 20


def ssh_key_identity(normalized: str) -> tuple[str, str, str]:
    """Return ``(key_id, key_type, fingerprint)`` for a normalized ``<type> <base64>`` public key.

    ``key_id`` is the hex SHA-256 of the key blob and the stable handle; ``fingerprint`` is the ``SHA256:`` form that
    ``ssh-keygen -lf`` prints, so a user can recognize their key.
    """
    key_type, blob_b64 = normalized.split(" ", 1)
    try:
        blob = base64.b64decode(blob_b64, validate=True)
    except ValueError:
        raise ValueError("ssh_public_key is not valid base64") from None
    digest = hashlib.sha256(blob).digest()
    return digest.hex(), key_type, "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


class GpuGithubAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    username: str

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        normalized = normalize_github_username(value)
        if normalized is None:
            raise ValueError("username is required")
        return normalized


class AddGpuSshKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    public_key: str
    comment: str | None = Field(default=None, max_length=128)

    @model_validator(mode="before")
    @classmethod
    def default_comment_from_key_line(cls, data):
        # A pasted line may carry the usual trailing comment (user@host); keep it as the label.
        if isinstance(data, dict) and isinstance(data.get("public_key"), str) and not data.get("comment"):
            parts = data["public_key"].strip().split(" ", 2)
            if len(parts) == 3 and parts[2].strip():
                data = {**data, "comment": parts[2].strip()[:128]}
        return data

    @field_validator("public_key")
    @classmethod
    def validate_public_key(cls, value: str) -> str:
        normalized = normalize_ssh_public_key(value)
        ssh_key_identity(normalized)
        return normalized

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, value: str | None) -> str | None:
        value = value.strip() if value else None
        if value and any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("comment must not contain control characters")
        return value or None


class GpuReservationMode(StrEnum):
    ON_DEMAND = "on_demand"
    RESIDENT = "resident"


class UpdateGpuReservationSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: GpuReservationMode


class UpdateResidentPowerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: GpuReservationMode
    confirm_shutdown: bool = Field(default=False, strict=True)


class ResidentProtectionChoice(BaseModel):
    """Periodic recovery points of a resident's boot disk: how many daily snapshots and weekly full backups to keep."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    snapshot_daily: int = Field(ge=0, le=30, strict=True)
    backup_weekly: int = Field(ge=0, le=30, strict=True)
    # The disk of a running instance is copied while it is in use; this must be agreed to, never assumed.
    force: bool = Field(strict=True)

    @model_validator(mode="after")
    def validate_choice(self):
        if not self.force:
            raise ValueError("force consent is required because the boot disk is in use")
        if not self.snapshot_daily and not self.backup_weekly:
            raise ValueError("keep at least one snapshot or backup")
        return self


class ResidentDisplayName(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    name: str

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = normalize_requested_instance_name(value)
        if not normalized:
            raise ValueError("name is required")
        return normalized


class GpuResidentInstanceRequest(ResidentDisplayName):
    """Non-secret VM shape for one always-on pooled GPU instance."""

    resident_id: UUID = Field(default_factory=uuid4)
    management: Literal["managed", "linked"] = "managed"
    power_mode: GpuReservationMode = GpuReservationMode.RESIDENT
    ssh_user: str | None = Field(default=None, pattern=r"^[a-z_][a-z0-9_-]{0,31}$")
    instance_id: str | None = None
    image_id: str | None = None
    flavor_id: str | None = None
    network_id: str | None = None
    availability_zone: str | None = None
    security_groups: list[str] = Field(default_factory=list, max_length=8)
    boot_volume_size_gb: int | None = Field(default=None, ge=1, le=16384)
    # Keep the VM on its private address: no floating IP is allocated and users connect through the reservation VPN.
    vpn_only: bool = Field(default=False, strict=True)
    # Without it, as from older clients, nothing is scheduled: copying a disk in use needs an explicit choice.
    protection: ResidentProtectionChoice | None = None

    @field_validator("image_id", "flavor_id", "instance_id", "network_id", "availability_zone")
    @classmethod
    def validate_optional_ids(cls, value: str | None, info) -> str | None:
        return _identifier(value, info.field_name) if value is not None else None

    @field_validator("security_groups")
    @classmethod
    def validate_security_groups(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("security_groups must not contain duplicates")
        return [_identifier(value, "security_group") for value in values]

    @model_validator(mode="after")
    def validate_management(self):
        if self.management == "linked":
            if self.power_mode != GpuReservationMode.RESIDENT:
                raise ValueError("linked instances must stay resident")
            if not self.instance_id:
                raise ValueError("instance_id is required for linked management")
            if self.model_fields_set & {
                "image_id",
                "flavor_id",
                "network_id",
                "availability_zone",
                "security_groups",
                "boot_volume_size_gb",
                "vpn_only",
                "protection",
            }:
                raise ValueError("VM creation fields are not allowed for linked management")
        else:
            if not self.image_id or not self.flavor_id:
                raise ValueError("image_id and flavor_id are required for managed management")
            if "instance_id" in self.model_fields_set:
                raise ValueError("instance_id is not allowed for managed management")
        return self


class ResidentAccessKey(BaseModel):
    """SSH identity for a pooled VM: a registered key, an existing Nova key pair name, a pasted public key or the public
    keys of a GitHub account."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    key_id: str | None = None
    key_name: str | None = None
    ssh_public_key: str | None = None
    github_username: str | None = None

    @field_validator("key_id")
    @classmethod
    def validate_key_id(cls, value: str | None) -> str | None:
        if value is not None and not _KEY_ID.fullmatch(value):
            raise ValueError("key_id is invalid")
        return value

    @field_validator("key_name")
    @classmethod
    def validate_key_name(cls, value: str | None) -> str | None:
        return _keypair_name(value) if value is not None else None

    @field_validator("ssh_public_key")
    @classmethod
    def validate_public_key(cls, value: str | None) -> str | None:
        return normalize_ssh_public_key(value) if value is not None else None

    @field_validator("github_username")
    @classmethod
    def validate_github_username(cls, value: str | None) -> str | None:
        return normalize_github_username(value)

    @model_validator(mode="after")
    def require_one_key(self) -> ResidentAccessKey:
        if sum(bool(value) for value in (self.key_id, self.key_name, self.ssh_public_key, self.github_username)) != 1:
            raise ValueError("Provide exactly one of key_id, key_name, ssh_public_key or github_username")
        return self


MAX_NOTE_LENGTH = 120


class ResidentBooking(ResidentAccessKey):
    """A resident reservation's access key plus the short label shown on the timeline."""

    gpu_indices: list[StrictInt] | None = None
    note: str | None = None

    @field_validator("note")
    @classmethod
    def validate_note(cls, value: str | None) -> str | None:
        value = value.strip() if value else None
        if value and (len(value) > MAX_NOTE_LENGTH or any(ord(char) < 32 or ord(char) == 127 for char in value)):
            raise ValueError("note is invalid")
        return value or None


def _validate_resident_window(start: datetime, end: datetime) -> None:
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    if end <= start:
        raise ValueError("ends_at must be after starts_at")
    if end - start > MAX_RESERVATION_DURATION:
        raise ValueError("GPU reservations cannot exceed 48 hours")


class CreateResidentReservationRequest(ResidentBooking):
    reservation_id: UUID = Field(default_factory=uuid4)
    resident_id: UUID
    starts_at: AwareDatetime = Field(description=STARTS_AT_DESCRIPTION)
    ends_at: AwareDatetime = Field(description=ENDS_AT_DESCRIPTION)

    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def normalize_times(cls, value) -> datetime:
        return aware_timestamp(value).replace(microsecond=0)

    @model_validator(mode="after")
    def validate_window(self) -> CreateResidentReservationRequest:
        _validate_resident_window(self.starts_at, self.ends_at)
        return self


class UpdateResidentReservationRequest(ResidentBooking):
    revision: str
    starts_at: AwareDatetime = Field(description=STARTS_AT_DESCRIPTION)
    ends_at: AwareDatetime = Field(description=ENDS_AT_DESCRIPTION)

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


class GpuBookingQuotaUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: StrictInt | None = Field(ge=0, le=2**31 - 1)


class GpuBookingAccessWindowUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    pre_enabled: bool
    pre_minutes: int = Field(ge=0, le=120)
    post_enabled: bool
    post_minutes: int = Field(ge=0, le=120)
