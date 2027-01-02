"""Durable intent for volumes that several resident instances mount at the same time."""

from datetime import UTC, datetime

from sqlalchemy import CHAR, INT, JSON, VARCHAR, ForeignKey, Index, UniqueConstraint
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class _Journal:
    status: Mapped[str] = mapped_column(VARCHAR(8))
    step: Mapped[str] = mapped_column(VARCHAR(32))
    last_error_code: Mapped[str | None] = mapped_column(VARCHAR(96))
    revision: Mapped[int] = mapped_column(INT, default=1)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    step_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))

    def advance(self, step: str, now: datetime, *, status: str = "working", error: str | None = None) -> None:
        self.step, self.status, self.last_error_code = step, status, error
        self.revision += 1
        self.updated_at = self.step_at = now.astimezone(UTC).replace(tzinfo=None)


class GpuSharedVolumeNode(_Journal, Base):
    """An instance prepared for shared volumes. No foreign key: a removed instance keeps its number forever, because
    the kernel identifies members by number and another machine must never be taken for the old one."""

    __tablename__ = "gpu_shared_volume_nodes"

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    resident_id: Mapped[str] = mapped_column(CHAR(36))
    domain_id: Mapped[str] = mapped_column(VARCHAR(64))
    project_id: Mapped[str] = mapped_column(VARCHAR(64))  # Nova attaches a volume only inside its own project.
    number: Mapped[int] = mapped_column(INT)
    address: Mapped[str] = mapped_column(VARCHAR(45))
    enrolled: Mapped[bool] = mapped_column(default=False)
    retired: Mapped[bool] = mapped_column(default=False)
    changes: Mapped[int] = mapped_column(INT, default=0)
    table_ack: Mapped[int] = mapped_column(INT, default=0)
    allow_restart: Mapped[bool] = mapped_column(default=False)
    confirmed_ids: Mapped[list] = mapped_column(JSON)  # Bookings that the manager agreed to interrupt.

    __table_args__ = (
        UniqueConstraint("resident_id", name="uq_gpu_shared_node_resident"),
        UniqueConstraint("project_id", "number", name="uq_gpu_shared_node_number"),
    )


class GpuSharedVolume(_Journal, Base):
    __tablename__ = "gpu_shared_volumes"

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)  # Also the file system UUID.
    domain_id: Mapped[str] = mapped_column(VARCHAR(64))
    project_id: Mapped[str] = mapped_column(VARCHAR(64))
    user_id: Mapped[str] = mapped_column(VARCHAR(64))
    name: Mapped[str] = mapped_column(VARCHAR(48))
    size_gb: Mapped[int] = mapped_column(INT)
    volume_id: Mapped[str | None] = mapped_column(CHAR(36))
    formatted: Mapped[bool] = mapped_column(default=False)

    __table_args__ = (
        UniqueConstraint("domain_id", "user_id", "name", name="uq_gpu_shared_volume_name"),
        UniqueConstraint("volume_id", name="uq_gpu_shared_volume_native"),
        Index("idx_gpu_shared_volume_work", "status", "updated_at"),
    )


class GpuSharedVolumeMember(_Journal, Base):
    __tablename__ = "gpu_shared_volume_members"

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    shared_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("gpu_shared_volumes.id", name="fk_gpu_shared_member_volume")
    )
    resident_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("gpu_resident_instances.resident_id", name="fk_gpu_shared_member_resident")
    )
    access_user: Mapped[str] = mapped_column(VARCHAR(32))
    mount_path: Mapped[str] = mapped_column(VARCHAR(160))
    leaving: Mapped[bool] = mapped_column(default=False)

    __table_args__ = (
        UniqueConstraint("shared_id", "resident_id", name="uq_gpu_shared_member"),
        Index("idx_gpu_shared_member_resident", "resident_id"),
        Index("idx_gpu_shared_member_work", "status", "updated_at"),
    )


class GpuSharedVolumeClient(Base):
    """The RADOS client through which one member reaches the volume. It must be known before the member stalls: Ceph
    forgets a silent client within a minute."""

    __tablename__ = "gpu_shared_volume_clients"

    member_id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    shared_id: Mapped[str] = mapped_column(CHAR(36))
    address: Mapped[str | None] = mapped_column(VARCHAR(80))
    candidate: Mapped[str | None] = mapped_column(VARCHAR(80))  # Seen once; the second time makes it the address.
    generation: Mapped[str | None] = mapped_column(CHAR(16))  # Of its heartbeat; every mount has another one.
    host_id: Mapped[str | None] = mapped_column(VARCHAR(64))
    seen_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6))  # Everything above was right at this time.
    blocked_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6))
    checked_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))

    __table_args__ = (Index("idx_gpu_shared_client_volume", "shared_id"),)


class GpuSharedVolumeFence(Base):
    """This heartbeat can never write again, so the others may recover its journal. One row per node number: an older
    heartbeat is gone from the disk when the number mounts again."""

    __tablename__ = "gpu_shared_volume_fences"

    shared_id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    number: Mapped[int] = mapped_column(INT, primary_key=True, autoincrement=False)
    generation: Mapped[str] = mapped_column(CHAR(16))
    reason: Mapped[str] = mapped_column(VARCHAR(16))  # blocked | restarted
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
