"""Operator-declared VLAN configuration of a switch port (never inferred, never SNMP/LLDP)."""

from datetime import UTC, datetime

from sqlalchemy import VARCHAR, DateTime, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(UTC)


class InfrastructureDeclaredPortVlan(Base):
    __tablename__ = "infrastructure_declared_port_vlans"
    __table_args__ = (UniqueConstraint("switch_id", "switch_port", name="uq_infrastructure_declared_port_vlans_port"),)

    id: Mapped[str] = mapped_column(VARCHAR(36), primary_key=True)
    switch_id: Mapped[str] = mapped_column(VARCHAR(160), nullable=False)
    switch_port: Mapped[str] = mapped_column(VARCHAR(128), nullable=False)
    mode: Mapped[str] = mapped_column(VARCHAR(16), nullable=False)
    access_vlan: Mapped[int | None] = mapped_column(Integer, nullable=True)
    native_vlan: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tagged_vlans: Mapped[str | None] = mapped_column(VARCHAR(2048), nullable=True)
    note: Mapped[str | None] = mapped_column(VARCHAR(255), nullable=True)
    created_by_user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    updated_by_user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
