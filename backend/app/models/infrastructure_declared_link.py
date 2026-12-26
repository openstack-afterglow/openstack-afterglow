"""Operator-declared host NIC ↔ switch port cables (never inferred, never LLDP)."""

from datetime import UTC, datetime

from sqlalchemy import VARCHAR, DateTime, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(UTC)


class InfrastructureDeclaredLink(Base):
    __tablename__ = "infrastructure_declared_links"
    __table_args__ = (UniqueConstraint("host_id", "host_interface", name="uq_infrastructure_declared_links_nic"),)

    id: Mapped[str] = mapped_column(VARCHAR(36), primary_key=True)
    host_id: Mapped[str] = mapped_column(VARCHAR(260), nullable=False)
    host_interface: Mapped[str] = mapped_column(VARCHAR(32), nullable=False)
    switch_id: Mapped[str | None] = mapped_column(VARCHAR(128), nullable=True, index=True)
    switch_name: Mapped[str | None] = mapped_column(VARCHAR(128), nullable=True)
    switch_port: Mapped[str] = mapped_column(VARCHAR(128), nullable=False)
    physical_network: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)
    vlans: Mapped[str | None] = mapped_column(VARCHAR(255), nullable=True)
    note: Mapped[str | None] = mapped_column(VARCHAR(255), nullable=True)
    created_by_user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    updated_by_user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
