"""관리자 공지(announcement) ORM 모델.

공지는 관리자가 전체/특정 프로젝트/특정 유저를 대상으로 발송하며,
사용자별 읽음 상태는 별도 announcement_reads 테이블로 추적한다.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import BIGINT, BOOLEAN, JSON, TEXT, VARCHAR, DateTime, ForeignKey, Index
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(UTC)


class Announcement(Base):
    """관리자가 발송하는 공지. target_type='all'|'project'|'user'."""

    __tablename__ = "announcements"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
    created_by_user_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    created_by_username: Mapped[str] = mapped_column(VARCHAR(255), nullable=False)
    title: Mapped[str] = mapped_column(VARCHAR(200), nullable=False)
    body: Mapped[str] = mapped_column(TEXT, nullable=False)
    severity: Mapped[str] = mapped_column(VARCHAR(16), nullable=False, default="info")
    target_type: Mapped[str] = mapped_column(VARCHAR(16), nullable=False)
    target_id: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(BOOLEAN, nullable=False, default=True)
    # 서비스가 만든 알림만 사용한다: 언어별로 렌더링할 값과, 사건·수신자마다 한 행만 허용하는 키.
    message_data: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(VARCHAR(190), nullable=True)

    __table_args__ = (
        Index("idx_announcements_active_target", "is_active", "target_type", "target_id"),
        Index("idx_announcements_created", "created_at"),
        Index("uq_announcement_dedupe", "dedupe_key", unique=True),
    )


class AnnouncementRead(Base):
    """유저별 공지 읽음 기록. (announcement_id, user_id) 복합 PK."""

    __tablename__ = "announcement_reads"

    announcement_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("announcements.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(VARCHAR(64), primary_key=True)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class UserLocale(Base):
    """사용자가 콘솔에서 마지막으로 고른 언어. 브라우저 없이 서버가 보내는 글(메일)에 쓴다."""

    __tablename__ = "user_locales"

    user_id: Mapped[str] = mapped_column(VARCHAR(64), primary_key=True)
    locale: Mapped[str] = mapped_column(VARCHAR(16), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True).with_variant(DATETIME(fsp=6), "mysql", "mariadb"), nullable=False, default=_now
    )
