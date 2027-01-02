"""Package view, repository analyses and package requests of resident GPU instances (SQL 145)."""

from datetime import datetime

from sqlalchemy import CHAR, INT, JSON, TEXT, VARCHAR, ForeignKey, Index, LargeBinary
from sqlalchemy.dialects.mysql import DATETIME, MEDIUMBLOB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

_BLOB = LargeBinary().with_variant(MEDIUMBLOB, "mysql", "mariadb")


def _resident(name: str):
    return ForeignKey("gpu_resident_instances.resident_id", name=name)


class GpuResidentPackageInventory(Base):
    """What the last ``apt-get update`` in the guest showed. Written by the worker only."""

    __tablename__ = "gpu_resident_package_inventories"

    resident_id: Mapped[str] = mapped_column(CHAR(36), _resident("fk_gpu_package_inventory_resident"), primary_key=True)
    domain_id: Mapped[str] = mapped_column(VARCHAR(64))
    operation_id: Mapped[str] = mapped_column(CHAR(36))
    refreshed_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    data: Mapped[dict] = mapped_column(JSON)
    # Compressed "name version" lines: tens of thousands of rows that are only searched.
    installed: Mapped[bytes] = mapped_column(_BLOB)
    available: Mapped[bytes] = mapped_column(_BLOB)


class GpuPackageRepositoryAnalysis(Base):
    """One fetch of a repository address. Also the cache, and the count for the limit of each person."""

    __tablename__ = "gpu_package_repository_analyses"
    __table_args__ = (
        Index("idx_gpu_package_analysis_resident", "resident_id", "subject", "created_at"),
        Index("idx_gpu_package_analysis_actor", "actor_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    resident_id: Mapped[str] = mapped_column(CHAR(36), _resident("fk_gpu_package_analysis_resident"))
    domain_id: Mapped[str] = mapped_column(VARCHAR(64))
    actor_id: Mapped[str] = mapped_column(VARCHAR(64))
    # Digest of everything the answer depends on.
    subject: Mapped[str] = mapped_column(CHAR(64))
    error_code: Mapped[str | None] = mapped_column(VARCHAR(96))
    data: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    # The binary OpenPGP keyring exactly as it was analysed; the guest gets these bytes.
    key_data: Mapped[bytes | None] = mapped_column(_BLOB)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))


class GpuPackageRequest(Base):
    __tablename__ = "gpu_package_requests"
    __table_args__ = (
        Index("idx_gpu_package_request_domain", "domain_id", "state", "created_at"),
        Index("idx_gpu_package_request_user", "user_id", "state", "created_at"),
        Index("idx_gpu_package_request_operation", "operation_id"),
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    resident_id: Mapped[str] = mapped_column(CHAR(36), _resident("fk_gpu_package_request_resident"))
    domain_id: Mapped[str] = mapped_column(VARCHAR(64))
    reservation_id: Mapped[str] = mapped_column(CHAR(36))
    project_id: Mapped[str] = mapped_column(VARCHAR(64))
    user_id: Mapped[str] = mapped_column(VARCHAR(64))
    user_name: Mapped[str] = mapped_column(VARCHAR(255))
    # requested, approved, installing, installed, failed, rejected or cancelled
    state: Mapped[str] = mapped_column(VARCHAR(16))
    packages: Mapped[list] = mapped_column(JSON)
    repository: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    reason: Mapped[str] = mapped_column(TEXT)
    # What was approved: the check, its digest, packages, removals and the repository.
    approved: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    decided_by: Mapped[str | None] = mapped_column(VARCHAR(64))
    decided_name: Mapped[str | None] = mapped_column(VARCHAR(255))
    decided_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6))
    decision_note: Mapped[str | None] = mapped_column(TEXT)
    operation_id: Mapped[str | None] = mapped_column(CHAR(36))
    error_code: Mapped[str | None] = mapped_column(VARCHAR(96))
    revision: Mapped[int] = mapped_column(INT, default=1)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
