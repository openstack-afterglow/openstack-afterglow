"""Endpoint and identity of a resident server outside of OpenStack (SQL 140)."""

from datetime import datetime

from sqlalchemy import CHAR, INT, VARCHAR, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GpuExternalServer(Base):
    """Unique across all domains: one server has one manager. The full host key is pinned on the resident row."""

    __tablename__ = "gpu_external_servers"
    __table_args__ = (
        UniqueConstraint("address", "ssh_port", name="uq_gpu_external_server_address"),
        UniqueConstraint("host_key_fingerprint", name="uq_gpu_external_server_host_key"),
    )

    resident_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey(
            "gpu_resident_instances.resident_id", name="fk_gpu_external_server_resident", ondelete="CASCADE"
        ),
        primary_key=True,
    )
    domain_id: Mapped[str] = mapped_column(VARCHAR(64))
    address: Mapped[str] = mapped_column(VARCHAR(45))
    ssh_port: Mapped[int] = mapped_column(INT)
    host_key_fingerprint: Mapped[str] = mapped_column(VARCHAR(64))
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
