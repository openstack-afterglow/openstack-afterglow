"""Resident replacement journal, independent of the legacy resident schema."""

from datetime import datetime

from sqlalchemy import CHAR, INT, JSON, VARCHAR, ForeignKey, Index
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GpuResidentResize(Base):
    __tablename__ = "gpu_resident_resizes"
    __table_args__ = (Index("idx_gpu_resident_resize_work", "result", "due_at"),)

    resident_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("gpu_resident_instances.resident_id", name="fk_gpu_resident_resize_resident"),
        primary_key=True,
    )
    id: Mapped[str] = mapped_column(CHAR(36))
    actor_id: Mapped[str] = mapped_column(VARCHAR(64))
    step: Mapped[str] = mapped_column(VARCHAR(32))
    result: Mapped[str | None] = mapped_column(VARCHAR(16))
    error_code: Mapped[str | None] = mapped_column(VARCHAR(96))
    revision: Mapped[int] = mapped_column(INT)
    facts: Mapped[dict] = mapped_column(JSON)
    step_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    due_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
