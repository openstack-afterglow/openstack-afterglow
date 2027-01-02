"""Which S3 access keys people issued on the web. Keystone cannot store a name for them."""

from datetime import datetime

from sqlalchemy import CHAR, VARCHAR, DateTime, Index, UniqueConstraint
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class OwnAccessKey(Base):
    """The public half only: there is no column for the secret."""

    __tablename__ = "own_access_keys"
    __table_args__ = (
        UniqueConstraint("access_key", name="uq_own_access_keys_access_key"),
        Index("idx_own_access_keys_user", "user_id"),
    )

    id: Mapped[str] = mapped_column(CHAR(32), primary_key=True)
    # Empty from just before Keystone is asked until its answer is stored.
    access_key: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)
    user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    project_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    name: Mapped[str] = mapped_column(VARCHAR(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True).with_variant(DATETIME(fsp=6), "mysql", "mariadb"), nullable=False
    )
