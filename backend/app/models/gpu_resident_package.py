"""Journal of package operations in resident guests."""

from datetime import datetime

from sqlalchemy import CHAR, INT, JSON, TEXT, VARCHAR, ForeignKey, Index, UniqueConstraint
from sqlalchemy.dialects.mysql import DATETIME, MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GpuResidentPackageOperation(Base):
    __tablename__ = "gpu_resident_package_operations"
    __table_args__ = (
        UniqueConstraint("active_resident_id", name="uq_gpu_resident_package_active"),
        Index("idx_gpu_resident_package_resident", "resident_id", "created_at"),
        Index("idx_gpu_resident_package_work", "outcome", "due_at"),
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    resident_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("gpu_resident_instances.resident_id", name="fk_gpu_resident_package_resident")
    )
    # The resident while the operation is unfinished, NULL afterwards.
    active_resident_id: Mapped[str | None] = mapped_column(CHAR(36))
    domain_id: Mapped[str] = mapped_column(VARCHAR(64))
    actor_id: Mapped[str] = mapped_column(VARCHAR(64))
    kind: Mapped[str] = mapped_column(VARCHAR(16))
    step: Mapped[str] = mapped_column(VARCHAR(16))
    phase: Mapped[str | None] = mapped_column(VARCHAR(16))
    outcome: Mapped[str | None] = mapped_column(VARCHAR(16))
    error_code: Mapped[str | None] = mapped_column(VARCHAR(96))
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    revision: Mapped[int] = mapped_column(INT, default=1)
    request: Mapped[dict] = mapped_column(JSON)
    affected: Mapped[list] = mapped_column(JSON)
    report: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    log: Mapped[str | None] = mapped_column(TEXT().with_variant(MEDIUMTEXT, "mysql", "mariadb"))
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    started_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6))
    contact_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6))
    due_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    finished_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6))
