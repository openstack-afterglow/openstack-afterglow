"""Revisioned future-enrollment policy and credential-free review decisions."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import BOOLEAN, INT, JSON, TEXT, VARCHAR, DateTime, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.domain_quotas import QuotaMap


class EnrollmentPolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(strict=True, ge=0)
    public_signup_enabled: bool = Field(strict=True)
    public_signup_button_visible: bool = Field(strict=True)
    approval_mode: Literal["auto", "admin"]
    personal_quotas: QuotaMap
    # None keeps the stored list (older clients); [] removes the extra restriction.
    allowed_signup_emails: list[str] | None = Field(default=None, max_length=200)


class EnrollmentPolicy(Base):
    __tablename__ = "enrollment_policy"

    id: Mapped[int] = mapped_column(INT, primary_key=True, autoincrement=False)
    revision: Mapped[int] = mapped_column(INT, nullable=False)
    public_signup_enabled: Mapped[bool] = mapped_column(BOOLEAN, nullable=False)
    public_signup_button_visible: Mapped[bool] = mapped_column(BOOLEAN, nullable=False, server_default="1")
    approval_mode: Mapped[str] = mapped_column(VARCHAR(16), nullable=False)
    personal_quotas: Mapped[dict] = mapped_column(JSON, nullable=False)
    # Exact addresses and "@domain" entries; NULL or [] adds no restriction.
    allowed_signup_emails: Mapped[list | None] = mapped_column(JSON, nullable=True)
    updated_by_user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SignupRequest(Base):
    __tablename__ = "signup_requests"

    id: Mapped[str] = mapped_column(VARCHAR(36), primary_key=True)
    source: Mapped[str] = mapped_column(VARCHAR(16), nullable=False)
    identity_hash: Mapped[str] = mapped_column(VARCHAR(64), nullable=False, unique=True)
    binding_hash: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    email: Mapped[str] = mapped_column(VARCHAR(255), nullable=False)
    domain_id: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)
    provider_id: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)
    status: Mapped[str] = mapped_column(VARCHAR(16), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by_user_id: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consumed_by_user_id: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)
    # Administrator-approved OIDC signup only; NULL for every other request.
    # No Keystone account exists while a request waits. The chosen sign-in secret is kept only
    # as AES-GCM ciphertext bound to this row (sealed_credential) and is erased on approval,
    # rejection and expiry; the plaintext is never stored or logged.
    username: Mapped[str | None] = mapped_column(VARCHAR(255), nullable=True)
    claim_email: Mapped[str | None] = mapped_column(VARCHAR(320), nullable=True)
    user_id: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)
    account_marker: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)
    account_state: Mapped[str | None] = mapped_column(VARCHAR(16), nullable=True)
    mailbox_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sealed_credential: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set by the first provider login after approval (fresh verified-email and account-state
    # check). Until then the approved account cannot be used through any other sign-in method.
    first_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("idx_signup_request_status_id", "status", "id"),)


class NativeMappingRule(Base):
    """Exact Keystone mapping rules Afterglow added for approved accounts.

    The pinned operator document plus exactly these rules, in id order, is the
    only accepted native mapping. Rows are restored into Keystone when missing.
    """

    __tablename__ = "native_mapping_rules"

    id: Mapped[int] = mapped_column(INT, primary_key=True, autoincrement=True)
    provider_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    mapping_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    email: Mapped[str] = mapped_column(VARCHAR(255), nullable=False)
    username: Mapped[str] = mapped_column(VARCHAR(255), nullable=False)
    user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    request_id: Mapped[str | None] = mapped_column(VARCHAR(36), nullable=True)
    rule: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    __table_args__ = (UniqueConstraint("mapping_id", "email", name="uq_native_mapping_rule_email"),)
