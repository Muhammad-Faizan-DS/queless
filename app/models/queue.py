"""Digital queues, tokens, check-ins, walk-ins, and transfer models (8 tables)."""

from datetime import date, datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.models.mixins import TimestampMixin, utcnow

if TYPE_CHECKING:
    from app.models.analytics_ml import CustomerFeedback, Notification, WaitTimePrediction
    from app.models.business import Branch, BranchCounter
    from app.models.identity import User
    from app.models.operations import Service, StaffProfile


class CustomerProfile(TimestampMixin, Base):
    """Table 29: Customer profile extending User with queue preferences & reliability metrics."""

    __tablename__ = "customer_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    preferred_branch_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("branches.id", ondelete="SET NULL"),
        nullable=True,
    )
    loyalty_points: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    no_show_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    user: Mapped["User"] = relationship(back_populates="customer_profile")
    preferred_branch: Mapped[Optional["Branch"]] = relationship(back_populates="preferred_customers")
    tokens: Mapped[List["QueueToken"]] = relationship(back_populates="customer")


class Queue(TimestampMixin, Base):
    """Table 30: Daily service queue at a specific branch."""

    __tablename__ = "queues"
    __table_args__ = (UniqueConstraint("branch_id", "service_id", "queue_date", name="uq_branch_service_date_queue"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), nullable=False, index=True)
    queue_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    prefix: Mapped[str] = mapped_column(String(5), nullable=False, default="A")
    current_serving_number: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_issued_number: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_capacity: Mapped[int] = mapped_column(Integer, default=150, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)

    branch: Mapped["Branch"] = relationship(back_populates="queues")
    service: Mapped["Service"] = relationship(back_populates="queues")
    tokens: Mapped[List["QueueToken"]] = relationship(back_populates="queue", cascade="all, delete-orphan")
    pause_logs: Mapped[List["QueuePauseLog"]] = relationship(back_populates="queue", cascade="all, delete-orphan")


class QueueToken(TimestampMixin, Base):
    """Table 31: Booked digital queue token tracked by customer and managed by staff."""

    __tablename__ = "queue_tokens"
    __table_args__ = (UniqueConstraint("queue_id", "token_number", name="uq_queue_token_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    queue_id: Mapped[int] = mapped_column(ForeignKey("queues.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("customer_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    assigned_staff_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("staff_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    counter_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("branch_counters.id", ondelete="SET NULL"),
        nullable=True,
    )
    token_number: Mapped[int] = mapped_column(Integer, nullable=False)
    token_code: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    customer_name: Mapped[str] = mapped_column(String(120), nullable=False)
    customer_phone: Mapped[Optional[str]] = mapped_column(String(25), nullable=True)
    booking_channel: Mapped[str] = mapped_column(String(20), default="online", nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="waiting", nullable=False, index=True)
    estimated_wait_mins: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    actual_wait_mins: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    called_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    serving_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    queue: Mapped["Queue"] = relationship(back_populates="tokens")
    customer: Mapped[Optional["CustomerProfile"]] = relationship(back_populates="tokens")
    assigned_staff: Mapped[Optional["StaffProfile"]] = relationship(back_populates="assigned_tokens")
    counter: Mapped[Optional["BranchCounter"]] = relationship()
    status_history: Mapped[List["TokenStatusHistory"]] = relationship(
        back_populates="token",
        cascade="all, delete-orphan",
    )
    check_in: Mapped[Optional["TokenCheckIn"]] = relationship(
        back_populates="token",
        uselist=False,
        cascade="all, delete-orphan",
    )
    walk_in: Mapped[Optional["WalkInRegistration"]] = relationship(
        back_populates="token",
        uselist=False,
        cascade="all, delete-orphan",
    )
    transfers: Mapped[List["AppointmentTransfer"]] = relationship(
        back_populates="token",
        cascade="all, delete-orphan",
    )
    feedback: Mapped[Optional["CustomerFeedback"]] = relationship(
        back_populates="token",
        uselist=False,
        cascade="all, delete-orphan",
    )
    notifications: Mapped[List["Notification"]] = relationship(back_populates="token")
    wait_predictions: Mapped[List["WaitTimePrediction"]] = relationship(back_populates="token")


class TokenStatusHistory(Base):
    """Table 32: Immutable audit trail of every token status transition."""

    __tablename__ = "token_status_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int] = mapped_column(ForeignKey("queue_tokens.id", ondelete="CASCADE"), nullable=False, index=True)
    changed_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    from_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    token: Mapped["QueueToken"] = relationship(back_populates="status_history")
    changed_by: Mapped[Optional["User"]] = relationship()


class TokenCheckIn(Base):
    """Table 33: Physical/QR check-in confirmation when customer arrives on site."""

    __tablename__ = "token_check_ins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int] = mapped_column(
        ForeignKey("queue_tokens.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    check_in_method: Mapped[str] = mapped_column(String(30), default="qr_scan", nullable=False)
    checked_in_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    verified_by_staff_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("staff_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )

    token: Mapped["QueueToken"] = relationship(back_populates="check_in")
    verified_by_staff: Mapped[Optional["StaffProfile"]] = relationship()


class QueuePauseLog(Base):
    """Table 34: Records when a queue is paused and resumed by staff."""

    __tablename__ = "queue_pause_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    queue_id: Mapped[int] = mapped_column(ForeignKey("queues.id", ondelete="CASCADE"), nullable=False, index=True)
    paused_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    paused_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resumed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    queue: Mapped["Queue"] = relationship(back_populates="pause_logs")
    paused_by: Mapped[Optional["User"]] = relationship()


class WalkInRegistration(Base):
    """Table 35: Reception/kiosk walk-in booking metadata linked to a token."""

    __tablename__ = "walk_in_registrations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int] = mapped_column(
        ForeignKey("queue_tokens.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    registered_by_staff_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("staff_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    kiosk_identifier: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    is_senior_or_urgent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    token: Mapped["QueueToken"] = relationship(back_populates="walk_in")
    registered_by_staff: Mapped[Optional["StaffProfile"]] = relationship()


class AppointmentTransfer(Base):
    """Table 36: Logs token transfers across queues or service counters."""

    __tablename__ = "appointment_transfers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int] = mapped_column(ForeignKey("queue_tokens.id", ondelete="CASCADE"), nullable=False, index=True)
    from_queue_id: Mapped[int] = mapped_column(ForeignKey("queues.id", ondelete="CASCADE"), nullable=False)
    to_queue_id: Mapped[int] = mapped_column(ForeignKey("queues.id", ondelete="CASCADE"), nullable=False)
    from_counter_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("branch_counters.id", ondelete="SET NULL"),
        nullable=True,
    )
    to_counter_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("branch_counters.id", ondelete="SET NULL"),
        nullable=True,
    )
    transferred_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    transferred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    token: Mapped["QueueToken"] = relationship(back_populates="transfers")
    from_queue: Mapped["Queue"] = relationship(foreign_keys=[from_queue_id])
    to_queue: Mapped["Queue"] = relationship(foreign_keys=[to_queue_id])
    from_counter: Mapped[Optional["BranchCounter"]] = relationship(foreign_keys=[from_counter_id])
    to_counter: Mapped[Optional["BranchCounter"]] = relationship(foreign_keys=[to_counter_id])
    transferred_by: Mapped[Optional["User"]] = relationship(foreign_keys=[transferred_by_user_id])
