"""Versioned system-admin apt recipes. Only the confirmation fields are mutable."""

from datetime import datetime

from sqlalchemy import CHAR, INT, JSON, VARCHAR, LargeBinary
from sqlalchemy.dialects.mysql import BLOB, DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GpuAptTemplateVersion(Base):
    __tablename__ = "gpu_apt_template_versions"

    template_id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    version: Mapped[int] = mapped_column(INT, primary_key=True, autoincrement=False)
    recipe: Mapped[dict] = mapped_column(JSON)
    key_data: Mapped[bytes] = mapped_column(LargeBinary().with_variant(BLOB, "mysql", "mariadb"))
    fingerprint: Mapped[str] = mapped_column(CHAR(40))
    created_by: Mapped[str] = mapped_column(VARCHAR(64))
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    confirmed_by: Mapped[str | None] = mapped_column(VARCHAR(64))
    confirmed_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6))
