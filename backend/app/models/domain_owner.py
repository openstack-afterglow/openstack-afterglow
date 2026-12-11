"""Exactly one Afterglow owner per organization domain; never an authorization cache."""

from datetime import UTC, datetime

from sqlalchemy import VARCHAR, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(UTC)


class DomainOwner(Base):
    __tablename__ = "domain_owners"

    domain_id: Mapped[str] = mapped_column(VARCHAR(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False, index=True)
    updated_by_user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
