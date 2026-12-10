"""Business, branch, working hours, holidays, counters, and amenities models (8 tables)."""

from datetime import date, time
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String, Text, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.analytics_ml import DailyBranchMetric, NotificationTemplate
    from app.models.billing import BusinessSubscription, PaymentMethod
    from app.models.identity import User
    from app.models.operations import BranchService, ServiceCategory, StaffBranchAssignment, StaffProfile, StaffShift
    from app.models.queue import CustomerProfile, Queue


class BusinessCategory(TimestampMixin, Base):
    """Table 14: Industry categories (Clinic, Salon, Laboratory, Repair Shop, Service Center)."""

    __tablename__ = "business_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    businesses: Mapped[List["Business"]] = relationship(back_populates="category")


class Business(TimestampMixin, Base):
    """Table 15: Registered businesses on the QueueLess platform."""

    __tablename__ = "businesses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("business_categories.id", ondelete="RESTRICT"),
        nullable=False,
    )
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[str] = mapped_column(String(25), nullable=False)
    website: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    category: Mapped["BusinessCategory"] = relationship(back_populates="businesses")
    owner: Mapped["User"] = relationship(back_populates="owned_businesses")
    settings: Mapped[Optional["BusinessSetting"]] = relationship(
        back_populates="business",
        uselist=False,
        cascade="all, delete-orphan",
    )
    branches: Mapped[List["Branch"]] = relationship(back_populates="business", cascade="all, delete-orphan")
    service_categories: Mapped[List["ServiceCategory"]] = relationship(
        back_populates="business",
        cascade="all, delete-orphan",
    )
    staff_members: Mapped[List["StaffProfile"]] = relationship(
        back_populates="business",
        cascade="all, delete-orphan",
    )
    subscriptions: Mapped[List["BusinessSubscription"]] = relationship(
        back_populates="business",
        cascade="all, delete-orphan",
    )
    payment_methods: Mapped[List["PaymentMethod"]] = relationship(
        back_populates="business",
        cascade="all, delete-orphan",
    )
    notification_templates: Mapped[List["NotificationTemplate"]] = relationship(
        back_populates="business",
        cascade="all, delete-orphan",
    )


class BusinessSetting(TimestampMixin, Base):
    """Table 16: Business-wide queue & booking policy configuration."""

    __tablename__ = "business_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    business_id: Mapped[int] = mapped_column(
        ForeignKey("businesses.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    allow_walk_ins: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    allow_online_booking: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    auto_cancel_no_show_mins: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    notify_before_turns: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", nullable=False)

    business: Mapped["Business"] = relationship(back_populates="settings")


class Branch(TimestampMixin, Base):
    """Table 17: Physical branches/locations belonging to a business."""

    __tablename__ = "branches"
    __table_args__ = (UniqueConstraint("business_id", "code", name="uq_branch_business_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str] = mapped_column(String(30), nullable=False)
    address_line: Mapped[str] = mapped_column(String(255), nullable=False)
    city: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    country: Mapped[str] = mapped_column(String(80), nullable=False, default="Pakistan")
    phone: Mapped[str] = mapped_column(String(25), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    business: Mapped["Business"] = relationship(back_populates="branches")
    working_hours: Mapped[List["BranchWorkingHour"]] = relationship(
        back_populates="branch",
        cascade="all, delete-orphan",
    )
    holidays: Mapped[List["BranchHoliday"]] = relationship(back_populates="branch", cascade="all, delete-orphan")
    counters: Mapped[List["BranchCounter"]] = relationship(back_populates="branch", cascade="all, delete-orphan")
    amenities: Mapped[List["BranchAmenity"]] = relationship(back_populates="branch", cascade="all, delete-orphan")
    branch_services: Mapped[List["BranchService"]] = relationship(
        back_populates="branch",
        cascade="all, delete-orphan",
    )
    staff_assignments: Mapped[List["StaffBranchAssignment"]] = relationship(
        back_populates="branch",
        cascade="all, delete-orphan",
    )
    staff_shifts: Mapped[List["StaffShift"]] = relationship(back_populates="branch", cascade="all, delete-orphan")
    queues: Mapped[List["Queue"]] = relationship(back_populates="branch", cascade="all, delete-orphan")
    preferred_customers: Mapped[List["CustomerProfile"]] = relationship(back_populates="preferred_branch")
    daily_metrics: Mapped[List["DailyBranchMetric"]] = relationship(
        back_populates="branch",
        cascade="all, delete-orphan",
    )


class BranchWorkingHour(TimestampMixin, Base):
    """Table 18: Weekly operating schedule (0=Monday..6=Sunday) per branch."""

    __tablename__ = "branch_working_hours"
    __table_args__ = (UniqueConstraint("branch_id", "day_of_week", name="uq_branch_day_of_week"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False)
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    open_time: Mapped[time] = mapped_column(Time, nullable=False)
    close_time: Mapped[time] = mapped_column(Time, nullable=False)
    is_closed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    branch: Mapped["Branch"] = relationship(back_populates="working_hours")


class BranchHoliday(TimestampMixin, Base):
    """Table 19: Special holiday closures for a branch."""

    __tablename__ = "branch_holidays"
    __table_args__ = (UniqueConstraint("branch_id", "holiday_date", name="uq_branch_holiday_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(String(150), nullable=False)

    branch: Mapped["Branch"] = relationship(back_populates="holidays")


class BranchCounter(TimestampMixin, Base):
    """Table 20: Service desks, consultation rooms, chairs, or repair bays at a branch."""

    __tablename__ = "branch_counters"
    __table_args__ = (UniqueConstraint("branch_id", "counter_code", name="uq_branch_counter_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    counter_code: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    branch: Mapped["Branch"] = relationship(back_populates="counters")
    staff_assignments: Mapped[List["StaffBranchAssignment"]] = relationship(back_populates="default_counter")


class BranchAmenity(TimestampMixin, Base):
    """Table 21: Waiting room amenities offered at a branch."""

    __tablename__ = "branch_amenities"
    __table_args__ = (UniqueConstraint("branch_id", "name", name="uq_branch_amenity_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    details: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)

    branch: Mapped["Branch"] = relationship(back_populates="amenities")
