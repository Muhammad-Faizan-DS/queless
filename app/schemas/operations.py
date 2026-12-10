"""Pydantic schemas for services, branch service offerings, staff, and shifts."""

from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

CODE_PATTERN = r"^[A-Z0-9_-]{2,30}$"


class ServiceCategoryCreate(BaseModel):
    """Input schema to create a service category inside a business."""

    name: str = Field(..., min_length=2, max_length=100, examples=["General Consultation"])
    description: Optional[str] = Field(default=None, max_length=255)


class ServiceCategoryResponse(BaseModel):
    """Output schema for service category."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    business_id: int
    name: str
    description: Optional[str] = None


class ServiceCreate(BaseModel):
    """Input schema to add a bookable service."""

    category_id: int = Field(..., gt=0)
    name: str = Field(..., min_length=2, max_length=120, examples=["Blood Pressure & Checkup"])
    code: str = Field(..., pattern=CODE_PATTERN, examples=["GEN-CHK"])
    description: Optional[str] = Field(default=None, max_length=1000)
    avg_duration_mins: int = Field(..., ge=5, le=240, examples=[15])
    buffer_mins: int = Field(default=5, ge=0, le=60)
    price: Decimal = Field(..., ge=0, le=100000, decimal_places=2, examples=["25.00"])


class ServiceUpdate(BaseModel):
    """Partial update schema for a service."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    avg_duration_mins: Optional[int] = Field(default=None, ge=5, le=240)
    buffer_mins: Optional[int] = Field(default=None, ge=0, le=60)
    price: Optional[Decimal] = Field(default=None, ge=0, le=100000, decimal_places=2)
    is_active: Optional[bool] = None


class ServiceResponse(BaseModel):
    """Output schema for a service."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    name: str
    code: str
    description: Optional[str] = None
    avg_duration_mins: int
    buffer_mins: int
    price: Decimal
    is_active: bool
    created_at: datetime


class BranchServiceAssign(BaseModel):
    """Input schema to enable a service at a specific branch."""

    service_id: int = Field(..., gt=0)
    custom_duration_mins: Optional[int] = Field(default=None, ge=5, le=240)
    custom_price: Optional[Decimal] = Field(default=None, ge=0, le=100000, decimal_places=2)
    is_available: bool = True


class BranchServiceResponse(BaseModel):
    """Output schema for a branch service assignment."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    branch_id: int
    service_id: int
    custom_duration_mins: Optional[int] = None
    custom_price: Optional[Decimal] = None
    is_available: bool


class StaffCreate(BaseModel):
    """Input schema to onboard a staff profile for an existing user."""

    user_id: int = Field(..., gt=0)
    employee_code: str = Field(..., pattern=CODE_PATTERN, examples=["EMP-101"])
    job_title: str = Field(..., min_length=2, max_length=100, examples=["Senior Physician"])
    bio: Optional[str] = Field(default=None, max_length=500)
    branch_id: int = Field(..., gt=0, description="Initial branch assignment")
    default_counter_id: Optional[int] = Field(default=None, gt=0)


class StaffUpdate(BaseModel):
    """Partial update schema for a staff profile."""

    job_title: Optional[str] = Field(default=None, min_length=2, max_length=100)
    bio: Optional[str] = Field(default=None, max_length=500)
    is_available: Optional[bool] = None


class StaffResponse(BaseModel):
    """Output schema for a staff member."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    business_id: int
    employee_code: str
    job_title: str
    bio: Optional[str] = None
    is_available: bool
    created_at: datetime


class StaffSkillAssign(BaseModel):
    """Input schema to link a staff member to a service skill."""

    service_id: int = Field(..., gt=0)
    proficiency_level: int = Field(default=3, ge=1, le=5)


class StaffSkillResponse(BaseModel):
    """Output schema for staff service skill."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    staff_id: int
    service_id: int
    proficiency_level: int


class StaffShiftCreate(BaseModel):
    """Input schema to schedule a staff shift at a branch."""

    branch_id: int = Field(..., gt=0)
    shift_date: date
    start_time: time
    end_time: time
    status: Literal["scheduled", "active", "completed", "cancelled"] = "scheduled"

    @model_validator(mode="after")
    def validate_shift_window(self) -> "StaffShiftCreate":
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class StaffShiftResponse(BaseModel):
    """Output schema for staff shift."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    staff_id: int
    branch_id: int
    shift_date: date
    start_time: time
    end_time: time
    status: str
