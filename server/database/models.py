"""SQLAlchemy models for accounts and completed race results."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Declarative metadata shared by account and match tables."""

    pass


class UserAccount(Base):
    """Account identity and password hash; plaintext credentials are never stored."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    login: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    matches_as_first: Mapped[list["MatchResult"]] = relationship(
        foreign_keys="MatchResult.player_one_id", back_populates="player_one"
    )
    matches_as_second: Mapped[list["MatchResult"]] = relationship(
        foreign_keys="MatchResult.player_two_id", back_populates="player_two"
    )


class MatchResult(Base):
    """Completed two-player result with database constraints on participants and winner."""

    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint("player_one_id != player_two_id", name="ck_match_distinct_players"),
        CheckConstraint(
            "winner_id = player_one_id OR winner_id = player_two_id",
            name="ck_match_winner_is_player",
        ),
        CheckConstraint("duration_seconds >= 0", name="ck_match_nonnegative_duration"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    player_one_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    player_two_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    winner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    player_one: Mapped[UserAccount] = relationship(
        foreign_keys=[player_one_id], back_populates="matches_as_first"
    )
    player_two: Mapped[UserAccount] = relationship(
        foreign_keys=[player_two_id], back_populates="matches_as_second"
    )
