"""The organization domain that provided a compute host, and the history of that statement (SQL 153)."""

from datetime import UTC, datetime

from sqlalchemy import BIGINT, INTEGER, VARCHAR, Index
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class HostProvider(Base):
    """An absent row and a NULL domain both mean: owned by the platform."""

    __tablename__ = "host_providers"
    __table_args__ = (Index("idx_host_providers_domain", "provider_domain_id"),)

    host_id: Mapped[str] = mapped_column(VARCHAR(64), primary_key=True)
    host_name: Mapped[str] = mapped_column(VARCHAR(255), nullable=False)
    provider_domain_id: Mapped[str | None] = mapped_column(VARCHAR(64))
    updated_by_user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=_now)


class HostProviderChange(Base):
    """Append-only. Committed together with the change it describes."""

    __tablename__ = "host_provider_changes"
    __table_args__ = (Index("idx_host_provider_changes_host", "host_id", "id"),)

    id: Mapped[int] = mapped_column(BIGINT().with_variant(INTEGER, "sqlite"), primary_key=True, autoincrement=True)
    host_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    host_name: Mapped[str] = mapped_column(VARCHAR(255), nullable=False)
    previous_domain_id: Mapped[str | None] = mapped_column(VARCHAR(64))
    provider_domain_id: Mapped[str | None] = mapped_column(VARCHAR(64))
    actor_user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    reason: Mapped[str | None] = mapped_column(VARCHAR(255))
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=_now)
