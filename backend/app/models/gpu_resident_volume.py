"""Durable intent and identity for resident data volumes."""

from datetime import UTC, datetime

from sqlalchemy import CHAR, INT, VARCHAR, ForeignKey, Index, UniqueConstraint, false
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GpuResidentVolume(Base):
    __tablename__ = "gpu_resident_volumes"

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    resident_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("gpu_resident_instances.resident_id", name="fk_gpu_resident_volume_resident")
    )
    domain_id: Mapped[str] = mapped_column(VARCHAR(64))
    project_id: Mapped[str] = mapped_column(VARCHAR(64))
    user_id: Mapped[str] = mapped_column(VARCHAR(64))
    access_user: Mapped[str] = mapped_column(VARCHAR(32))
    name: Mapped[str] = mapped_column(VARCHAR(48))
    size_gb: Mapped[int] = mapped_column(INT)
    target_size_gb: Mapped[int | None] = mapped_column(INT)
    volume_id: Mapped[str | None] = mapped_column(CHAR(36))
    fs_uuid: Mapped[str] = mapped_column(CHAR(36))
    mount_path: Mapped[str] = mapped_column(VARCHAR(128))
    operation: Mapped[str] = mapped_column(VARCHAR(8))
    step: Mapped[str] = mapped_column(VARCHAR(32))
    status: Mapped[str] = mapped_column(VARCHAR(8))
    last_error_code: Mapped[str | None] = mapped_column(VARCHAR(96))
    revision: Mapped[int] = mapped_column(INT, default=1)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    step_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))

    __table_args__ = (
        UniqueConstraint("resident_id", "user_id", "name", name="uq_gpu_resident_volume_name"),
        UniqueConstraint("volume_id", name="uq_gpu_resident_volume_native"),
        Index("idx_gpu_resident_volume_user", "domain_id", "user_id"),
        Index("idx_gpu_resident_volume_work", "status", "updated_at"),
    )

    def advance(self, step: str, now: datetime, *, status: str = "working", error: str | None = None) -> None:
        self.step = step
        self.status = status
        self.last_error_code = error
        self.revision += 1
        self.updated_at = self.step_at = now.astimezone(UTC).replace(tzinfo=None)


class GpuResidentVolumeLoan(Base):
    """Separate from owned volumes: older workers must never handle these rows."""

    __tablename__ = "gpu_resident_volume_loans"

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    resident_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("gpu_resident_instances.resident_id", name="fk_gpu_volume_loan_resident", ondelete="CASCADE"),
    )
    reservation_id: Mapped[str] = mapped_column(CHAR(36))
    domain_id: Mapped[str] = mapped_column(VARCHAR(64))
    project_id: Mapped[str] = mapped_column(VARCHAR(64))
    source_project_id: Mapped[str] = mapped_column(VARCHAR(64))
    user_id: Mapped[str] = mapped_column(VARCHAR(64))
    access_user: Mapped[str] = mapped_column(VARCHAR(32))
    name: Mapped[str] = mapped_column(VARCHAR(255))
    size_gb: Mapped[int] = mapped_column(INT)
    volume_id: Mapped[str] = mapped_column(CHAR(36))
    active_volume_id: Mapped[str | None] = mapped_column(CHAR(36))
    mount_path: Mapped[str] = mapped_column(VARCHAR(128))
    step: Mapped[str] = mapped_column(VARCHAR(32))
    release_requested: Mapped[bool] = mapped_column(default=False)
    # Afterglow created this volume for the booking and has not mounted it yet: the only state that allows a format.
    initialize: Mapped[bool] = mapped_column(default=False, server_default=false())
    transfer_id: Mapped[str | None] = mapped_column(CHAR(36))
    transfer_ciphertext: Mapped[str | None] = mapped_column(VARCHAR(512))
    last_error_code: Mapped[str | None] = mapped_column(VARCHAR(96))
    attempts: Mapped[int] = mapped_column(INT, default=0)
    revision: Mapped[int] = mapped_column(INT, default=1)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    step_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    next_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))

    __table_args__ = (
        UniqueConstraint("active_volume_id", name="uq_gpu_volume_loan_active"),
        Index("idx_gpu_volume_loan_resident", "resident_id", "user_id", "source_project_id"),
        Index("idx_gpu_volume_loan_work", "next_at", "step"),
    )


class GpuVolumeLoanAccess(Base):
    """Trust and temporary role a loan holds on its source project.

    No foreign key: the row must outlive a deleted resident until both are removed.
    """

    __tablename__ = "gpu_volume_loan_access"

    loan_id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    source_project_id: Mapped[str] = mapped_column(VARCHAR(64))
    trust_id: Mapped[str | None] = mapped_column(VARCHAR(64))
    role_id: Mapped[str | None] = mapped_column(VARCHAR(64))
    next_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))

    __table_args__ = (
        Index("idx_gpu_volume_loan_access_project", "source_project_id"),
        Index("idx_gpu_volume_loan_access_work", "next_at"),
    )
