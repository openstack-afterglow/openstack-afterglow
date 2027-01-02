"""Durable quota reservations for one Nova create, not GPU host bookings."""

from datetime import UTC, datetime

from sqlalchemy import JSON, BigInteger, DateTime, Index, Integer, String
from sqlalchemy.dialects.mysql import VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _ascii_key(size: int):
    column = VARCHAR(size, charset="ascii", collation="ascii_bin")
    return String(size).with_variant(column, "mysql", "mariadb")


class GpuAdmissionLock(Base):
    __tablename__ = "gpu_admission_lock"
    __table_args__ = {"mysql_engine": "InnoDB", "mariadb_engine": "InnoDB"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    generation: Mapped[int] = mapped_column(BigInteger)


class GpuAdmissionReservation(Base):
    __tablename__ = "gpu_admission_reservations"
    __table_args__ = (
        Index("ix_gpu_admission_domain_state", "domain_id", "state"),
        Index("ix_gpu_admission_project_state", "project_id", "state"),
        Index("ix_gpu_admission_server", "server_id"),
        {"mysql_engine": "InnoDB", "mariadb_engine": "InnoDB"},
    )

    source: Mapped[str] = mapped_column(_ascii_key(16), primary_key=True)
    provisioning_key: Mapped[str] = mapped_column(_ascii_key(255), primary_key=True)
    domain_id: Mapped[str] = mapped_column(String(64))
    project_id: Mapped[str] = mapped_column(String(64))
    flavor_id: Mapped[str] = mapped_column(String(64))
    demand: Mapped[dict[str, int]] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(String(16))
    server_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(UTC))
