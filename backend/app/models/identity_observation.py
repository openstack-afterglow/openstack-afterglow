"""When Afterglow first saw each Keystone account; Keystone itself keeps no creation time."""

from datetime import datetime

from sqlalchemy import BOOLEAN, INT, VARCHAR, DateTime
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

_Moment = DateTime(timezone=True).with_variant(DATETIME(fsp=6), "mysql", "mariadb")


class IdentityUserObservation(Base):
    """One row per account ID. IDs are never reused, so rows are never updated or removed."""

    __tablename__ = "identity_user_observations"

    user_id: Mapped[str] = mapped_column(VARCHAR(64), primary_key=True)
    # True for accounts that already existed at the first complete listing: their age is unknown.
    baseline: Mapped[bool] = mapped_column(BOOLEAN, nullable=False)
    first_observed_at: Mapped[datetime] = mapped_column(_Moment, nullable=False)
    # The latest complete listing that did not contain the account.
    absent_at: Mapped[datetime | None] = mapped_column(_Moment, nullable=True)


class IdentityObservationState(Base):
    """Start of the latest complete listing; its row also serializes observers."""

    __tablename__ = "identity_observation_state"

    id: Mapped[int] = mapped_column(INT, primary_key=True, autoincrement=False)
    observed_at: Mapped[datetime] = mapped_column(_Moment, nullable=False)
