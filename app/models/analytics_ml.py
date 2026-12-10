"""Notifications, customer feedback, analytics, audit logs, and ML prediction models (8 tables)."""

from datetime import date, datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.models.mixins import TimestampMixin, utcnow

if TYPE_CHECKING:
    from app.models.business import Branch, Business
    from app.models.identity import User
    from app.models.operations import Service
    from app.models.queue import QueueToken


class NotificationTemplate(TimestampMixin, Base):
    """Table 37: Reusable message templates per business for SMS/Email/Push notifications."""

    __tablename__ = "notification_templates"
    __table_args__ = (UniqueConstraint("business_id", "event_type", "channel", name="uq_template_biz_event_chan"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="push")
    subject: Mapped[str] = mapped_column(String(150), nullable=False)
    body_template: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    business: Mapped["Business"] = relationship(back_populates="notification_templates")
    notifications: Mapped[List["Notification"]] = relationship(back_populates="template")


class Notification(TimestampMixin, Base):
    """Table 38: Dispatched or queued alerts sent to customers and staff."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    token_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("queue_tokens.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    template_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("notification_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="push")
    recipient: Mapped[str] = mapped_column(String(150), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="sent")
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=True)

    user: Mapped[Optional["User"]] = relationship(back_populates="notifications")
    token: Mapped[Optional["QueueToken"]] = relationship(back_populates="notifications")
    template: Mapped[Optional["NotificationTemplate"]] = relationship(back_populates="notifications")


class CustomerFeedback(TimestampMixin, Base):
    """Table 39: Post-service ratings and waiting experience feedback."""

    __tablename__ = "customer_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int] = mapped_column(
        ForeignKey("queue_tokens.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    wait_satisfaction: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    token: Mapped["QueueToken"] = relationship(back_populates="feedback")


class DailyBranchMetric(TimestampMixin, Base):
    """Table 40: Aggregated daily waiting & throughput KPIs per branch (premium analytics)."""

    __tablename__ = "daily_branch_metrics"
    __table_args__ = (UniqueConstraint("branch_id", "metric_date", name="uq_branch_metric_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True)
    metric_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    no_show_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cancelled_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    avg_wait_mins: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    avg_rating: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    branch: Mapped["Branch"] = relationship(back_populates="daily_metrics")


class ServicePerformanceMetric(TimestampMixin, Base):
    """Table 41: Daily per-service throughput and average duration metrics."""

    __tablename__ = "service_performance_metrics"
    __table_args__ = (UniqueConstraint("service_id", "metric_date", name="uq_service_metric_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), nullable=False, index=True)
    metric_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    tokens_served: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    avg_service_duration_mins: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    peak_hour: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    service: Mapped["Service"] = relationship(back_populates="performance_metrics")


class AuditLog(Base):
    """Table 42: Security & administrative audit trail across the platform."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(60), nullable=False)
    resource_id: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    actor_user: Mapped[Optional["User"]] = relationship(back_populates="audit_logs")


class MLModelRegistry(TimestampMixin, Base):
    """Table 43: Trained scikit-learn model registry for wait-time prediction (Week 13 ML Serving)."""

    __tablename__ = "ml_model_registry"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    algorithm: Mapped[str] = mapped_column(String(80), nullable=False)
    mae_minutes: Mapped[float] = mapped_column(Float, nullable=False)
    r2_score: Mapped[float] = mapped_column(Float, nullable=False)
    training_samples: Mapped[int] = mapped_column(Integer, nullable=False)
    artifact_path: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    predictions: Mapped[List["WaitTimePrediction"]] = relationship(back_populates="ml_model")


class WaitTimePrediction(Base):
    """Table 44: Logged wait-time ML inference requests and predictions."""

    __tablename__ = "wait_time_predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(
        ForeignKey("ml_model_registry.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("queue_tokens.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    queue_length_ahead: Mapped[int] = mapped_column(Integer, nullable=False)
    active_counters: Mapped[int] = mapped_column(Integer, nullable=False)
    avg_service_duration_mins: Mapped[float] = mapped_column(Float, nullable=False)
    hour_of_day: Mapped[int] = mapped_column(Integer, nullable=False)
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    is_holiday_eve: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    predicted_wait_mins: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    ml_model: Mapped["MLModelRegistry"] = relationship(back_populates="predictions")
    token: Mapped[Optional["QueueToken"]] = relationship(back_populates="wait_predictions")
