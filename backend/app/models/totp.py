"""Per-user TOTP second-factor state. The active secret itself lives only in Keystone."""

from datetime import UTC, datetime

from sqlalchemy import BIGINT, INT, JSON, TEXT, VARCHAR, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class UserTotpFactor(Base):
    """One row per user: ``pending`` while the first code is unproven, then ``active``.

    ``sealed_secret`` exists only while pending, as AES-GCM ciphertext bound to this
    ``user_id`` and ``factor_id``; activation erases it and records the Keystone
    ``totp`` credential that holds the secret instead. ``revision`` makes the use of a
    recovery code a compare-and-swap.
    """

    __tablename__ = "user_totp_factors"

    user_id: Mapped[str] = mapped_column(VARCHAR(64), primary_key=True)
    # New for every enrolment, so material of an abandoned one can never be reused.
    factor_id: Mapped[str] = mapped_column(VARCHAR(36), nullable=False)
    state: Mapped[str] = mapped_column(VARCHAR(16), nullable=False)
    credential_id: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)
    sealed_secret: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # Highest RFC 6238 time step ever accepted; equal and earlier steps are replays.
    last_step: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    recovery_code_hashes: Mapped[list | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    revision: Mapped[int] = mapped_column(INT, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
