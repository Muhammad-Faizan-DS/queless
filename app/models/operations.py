"""Services, branch offerings, and staff management models (7 tables)."""

from datetime import date, time
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, Date, ForeignKey, Integer, Numeric, String, Text, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.analytics_ml import ServicePerformanceMetric
    from app.models.business import Branch, BranchCounter, Business
    from app.models.identity import User
    from app.models.queue import Queue, QueueToken


class ServiceCategory(TimestampMixin, Base):
    """Table 22: Grouping of services inside a business (e.g., Consultation, Diagnostics)."""

    __tablename__ = "service_categories"
    __table_args__ = (UniqueConstraint("business_id", "name", name="uq_service_category_business_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    business: Mapped["Business"] = relationship(back_populates="service_categories")
    services: Mapped[List["Service"]] = relationship(back_populates="category", cascade="all, delete-orphan")


class Service(TimestampMixin, Base):
    """Table 23: Specific bookable service offered by a business."""

    __tablename__ = "services"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("service_categories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    avg_duration_mins: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    buffer_mins: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    price: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False, default=0.0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    category: Mapped["ServiceCategory"] = relationship(back_populates="services")
    branch_services: Mapped[List["BranchService"]] = relationship(
        back_populates="service",
        cascade="all, delete-orphan",
    )
    staff_skills: Mapped[List["StaffServiceSkill"]] = relationship(
        back_populates="service",
        cascade="all, delete-orphan",
    )
    queues: Mapped[List["Queue"]] = relationship(back_populates="service", cascade="all, delete-orphan")
    performance_metrics: Mapped[List["ServicePerformanceMetric"]] = relationship(
        back_populates="service",
        cascade="all, delete-orphan",
    )


class BranchService(TimestampMixin, Base):
    """Table 24: Maps which services are enabled at each branch with optional duration/price overrides."""

    __tablename__ = "branch_services"
    __table_args__ = (UniqueConstraint("branch_id", "service_id", name="uq_branch_service"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), nullable=False, index=True)
    custom_duration_mins: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    custom_price: Mapped[Optional[float]] = mapped_column(Numeric(10, 2), nullable=True)
    is_available: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    branch: Mapped["Branch"] = relationship(back_populates="branch_services")
    service: Mapped["Service"] = relationship(back_populates="branch_services")


class StaffProfile(TimestampMixin, Base):
    """Table 25: Staff member profile linked to a user and a business."""

    __tablename__ = "staff_profiles"
    __table_args__ = (UniqueConstraint("business_id", "employee_code", name="uq_staff_business_emp_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    employee_code: Mapped[str] = mapped_column(String(30), nullable=False)
    job_title: Mapped[str] = mapped_column(String(100), nullable=False)
    bio: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_available: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    user: Mapped["User"] = relationship(back_populates="staff_profile")
    business: Mapped["Business"] = relationship(back_populates="staff_members")
    branch_assignments: Mapped[List["StaffBranchAssignment"]] = relationship(
        back_populates="staff",
        cascade="all, delete-orphan",
    )
    service_skills: Mapped[List["StaffServiceSkill"]] = relationship(
        back_populates="staff",
        cascade="all, delete-orphan",
    )
    shifts: Mapped[List["StaffShift"]] = relationship(back_populates="staff", cascade="all, delete-orphan")
    assigned_tokens: Mapped[List["QueueToken"]] = relationship(back_populates="assigned_staff")


class StaffBranchAssignment(TimestampMixin, Base):
    """Table 26: Assigns staff members to branches and default service counters."""

    __tablename__ = "staff_branch_assignments"
    __table_args__ = (UniqueConstraint("staff_id", "branch_id", name="uq_staff_branch"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    staff_id: Mapped[int] = mapped_column(
        ForeignKey("staff_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False)
    default_counter_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("branch_counters.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    staff: Mapped["StaffProfile"] = relationship(back_populates="branch_assignments")
    branch: Mapped["Branch"] = relationship(back_populates="staff_assignments")
    default_counter: Mapped[Optional["BranchCounter"]] = relationship(back_populates="staff_assignments")


class StaffServiceSkill(TimestampMixin, Base):
    """Table 27: Maps which services a staff member is qualified to serve."""

    __tablename__ = "staff_service_skills"
    __table_args__ = (UniqueConstraint("staff_id", "service_id", name="uq_staff_service_skill"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    staff_id: Mapped[int] = mapped_column(
        ForeignKey("staff_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), nullable=False)
    proficiency_level: Mapped[int] = mapped_column(Integer, default=3, nullable=False)

    staff: Mapped["StaffProfile"] = relationship(back_populates="service_skills")
    service: Mapped["Service"] = relationship(back_populates="staff_skills")


class StaffShift(TimestampMixin, Base):
    """Table 28: Scheduled shifts and break windows for staff members at branches."""

    __tablename__ = "staff_shifts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    staff_id: Mapped[int] = mapped_column(
        ForeignKey("staff_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False)
    shift_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="scheduled", nullable=False)

    staff: Mapped["StaffProfile"] = relationship(back_populates="shifts")
    branch: Mapped["Branch"] = relationship(back_populates="staff_shifts")
