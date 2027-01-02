"""Revisioned singleton for interactive second-factor enforcement."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import INT, VARCHAR, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

SecondFactorScope = Literal["none", "admins", "all"]


class SecondFactorPolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: SecondFactorScope
    revision: int = Field(strict=True, ge=0)


class SecondFactorPolicy(Base):
    __tablename__ = "second_factor_policy"

    id: Mapped[int] = mapped_column(INT, primary_key=True, autoincrement=False)
    scope: Mapped[SecondFactorScope] = mapped_column(VARCHAR(16), nullable=False)
    revision: Mapped[int] = mapped_column(INT, nullable=False)
    updated_by_user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
