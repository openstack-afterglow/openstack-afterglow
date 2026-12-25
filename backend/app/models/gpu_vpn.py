"""Reservation VPN state. WireGuard keys and configuration files are never stored here."""

from datetime import datetime

from sqlalchemy import BOOLEAN, CHAR, INT, JSON, VARCHAR, ForeignKey, Index, UniqueConstraint
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GpuResidentVpn(Base):
    """VPN settings and the observed private port of one resident instance."""

    __tablename__ = "gpu_resident_vpn"

    resident_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("gpu_resident_instances.resident_id", name="fk_gpu_resident_vpn_resident", ondelete="CASCADE"),
        primary_key=True,
    )
    domain_id: Mapped[str] = mapped_column(VARCHAR(64))
    project_id: Mapped[str] = mapped_column(VARCHAR(64))
    # True when the instance has no address users can reach directly.
    private_only: Mapped[bool] = mapped_column(BOOLEAN, default=False)
    manager_enabled: Mapped[bool] = mapped_column(BOOLEAN, default=False)
    ports: Mapped[list[int]] = mapped_column(JSON, default=list)
    network_id: Mapped[str | None] = mapped_column(VARCHAR(64))
    subnet_id: Mapped[str | None] = mapped_column(VARCHAR(64))
    address: Mapped[str | None] = mapped_column(VARCHAR(64))
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))

    __table_args__ = (
        Index("idx_gpu_resident_vpn_network", "project_id", "network_id"),
        Index("idx_gpu_resident_vpn_domain", "domain_id"),
    )

    @property
    def enabled(self) -> bool:
        return self.private_only or self.manager_enabled


class GpuVpnGateway(Base):
    """One Waygate server created by this feature for a project and network."""

    __tablename__ = "gpu_vpn_gateways"

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    domain_id: Mapped[str] = mapped_column(VARCHAR(64))
    project_id: Mapped[str] = mapped_column(VARCHAR(64))
    network_id: Mapped[str] = mapped_column(VARCHAR(64))
    subnet_id: Mapped[str | None] = mapped_column(VARCHAR(64))
    server_id: Mapped[str | None] = mapped_column(VARCHAR(64))
    generation: Mapped[int] = mapped_column(INT, default=1)
    step: Mapped[str] = mapped_column(VARCHAR(24), default="create")
    policy_supported: Mapped[bool | None] = mapped_column(BOOLEAN)
    last_error_code: Mapped[str | None] = mapped_column(VARCHAR(96))
    revision: Mapped[int] = mapped_column(INT, default=1)
    created_by: Mapped[str] = mapped_column(VARCHAR(64))
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    step_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))

    __table_args__ = (
        UniqueConstraint("project_id", "network_id", name="uq_gpu_vpn_gateway_network"),
        UniqueConstraint("server_id", name="uq_gpu_vpn_gateway_server"),
        Index("idx_gpu_vpn_gateway_domain", "domain_id"),
    )


class GpuVpnProfile(Base):
    """One user's Waygate client on a managed gateway."""

    __tablename__ = "gpu_vpn_profiles"

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    gateway_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("gpu_vpn_gateways.id", name="fk_gpu_vpn_profile_gateway")
    )
    user_id: Mapped[str] = mapped_column(VARCHAR(64))
    resident_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    client_id: Mapped[str | None] = mapped_column(VARCHAR(64))
    generation: Mapped[int] = mapped_column(INT, default=1)
    step: Mapped[str] = mapped_column(VARCHAR(24), default="create")
    # Destinations that may be open in Waygate now; widened before a write and narrowed only after it succeeds.
    applied: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # Private addresses routed by the file the user last downloaded.
    issued_addresses: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True))
    last_error_code: Mapped[str | None] = mapped_column(VARCHAR(96))
    revision: Mapped[int] = mapped_column(INT, default=1)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    step_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))

    __table_args__ = (
        UniqueConstraint("gateway_id", "user_id", name="uq_gpu_vpn_profile_user"),
        Index("idx_gpu_vpn_profile_user", "user_id"),
    )
