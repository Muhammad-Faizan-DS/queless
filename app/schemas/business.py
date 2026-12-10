"""Pydantic schemas for businesses, branches, working hours, holidays, and counters."""

from datetime import date, datetime, time
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
CODE_PATTERN = r"^[A-Z0-9_-]{2,20}$"
PHONE_PATTERN = r"^\+?[0-9\-\s]{7,20}$"


class BusinessCategoryResponse(BaseModel):
    """Output schema for business industry category."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str
    description: Optional[str] = None


class BusinessCreate(BaseModel):
    """Input schema to register a new business on QueueLess."""

    name: str = Field(..., min_length=2, max_length=150, examples=["CarePlus Medical Clinic"])
    slug: str = Field(
        ...,
        min_length=3,
        max_length=120,
        pattern=SLUG_PATTERN,
        description="URL-safe lowercase slug",
        examples=["careplus-clinic"],
    )
    category_id: int = Field(..., gt=0, description="Business category ID")
    email: EmailStr
    phone: str = Field(..., pattern=PHONE_PATTERN, examples=["+92-42-35761234"])
    website: Optional[str] = Field(default=None, max_length=255, pattern=r"^https?://.+")
    description: Optional[str] = Field(default=None, max_length=1000)


class BusinessUpdate(BaseModel):
    """Partial update schema for business profile."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    phone: Optional[str] = Field(default=None, pattern=PHONE_PATTERN)
    website: Optional[str] = Field(default=None, max_length=255, pattern=r"^https?://.+")
    description: Optional[str] = Field(default=None, max_length=1000)
    is_active: Optional[bool] = None


class BusinessSettingUpdate(BaseModel):
    """Input schema for updating business queue policy settings."""

    allow_walk_ins: Optional[bool] = None
    allow_online_booking: Optional[bool] = None
    auto_cancel_no_show_mins: Optional[int] = Field(default=None, ge=5, le=120)
    notify_before_turns: Optional[int] = Field(default=None, ge=1, le=10)
    timezone: Optional[str] = Field(default=None, min_length=2, max_length=64)


class BusinessSettingResponse(BaseModel):
    """Output schema for business queue policy settings."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    business_id: int
    allow_walk_ins: bool
    allow_online_booking: bool
    auto_cancel_no_show_mins: int
    notify_before_turns: int
    timezone: str


class BusinessResponse(BaseModel):
    """Output schema for a registered business."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    category_id: int
    owner_id: int
    email: EmailStr
    phone: str
    website: Optional[str] = None
    description: Optional[str] = None
    is_active: bool
    created_at: datetime


class BranchCreate(BaseModel):
    """Input schema to add a physical branch to a business."""

    name: str = Field(..., min_length=2, max_length=120, examples=["Gulberg Main Branch"])
    code: str = Field(..., pattern=CODE_PATTERN, examples=["GLB-01"])
    address_line: str = Field(..., min_length=5, max_length=255)
    city: str = Field(..., min_length=2, max_length=80, examples=["Lahore"])
    country: str = Field(default="Pakistan", min_length=2, max_length=80)
    phone: str = Field(..., pattern=PHONE_PATTERN)


class BranchUpdate(BaseModel):
    """Partial update schema for branch details."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    address_line: Optional[str] = Field(default=None, min_length=5, max_length=255)
    city: Optional[str] = Field(default=None, min_length=2, max_length=80)
    phone: Optional[str] = Field(default=None, pattern=PHONE_PATTERN)
    is_active: Optional[bool] = None


class BranchResponse(BaseModel):
    """Output schema for branch details."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    business_id: int
    name: str
    code: str
    address_line: str
    city: str
    country: str
    phone: str
    is_active: bool
    created_at: datetime


class WorkingHourItem(BaseModel):
    """Input schema for a single weekday operating schedule."""

    day_of_week: int = Field(..., ge=0, le=6, description="0=Monday through 6=Sunday")
    open_time: time = Field(..., examples=["09:00:00"])
    close_time: time = Field(..., examples=["18:00:00"])
    is_closed: bool = False

    @model_validator(mode="after")
    def validate_times(self) -> "WorkingHourItem":
        if not self.is_closed and self.close_time <= self.open_time:
            raise ValueError("close_time must be strictly after open_time when branch is open")
        return self


class WorkingHoursBatchRequest(BaseModel):
    """Batch upsert schema for branch weekly working hours."""

    hours: List[WorkingHourItem] = Field(..., min_length=1, max_length=7)


class WorkingHourResponse(BaseModel):
    """Output schema for branch working hour."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    branch_id: int
    day_of_week: int
    open_time: time
    close_time: time
    is_closed: bool


class HolidayCreate(BaseModel):
    """Input schema to schedule a branch holiday closure."""

    holiday_date: date
    reason: str = Field(..., min_length=2, max_length=150)


class HolidayResponse(BaseModel):
    """Output schema for branch holiday."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    branch_id: int
    holiday_date: date
    reason: str


class CounterCreate(BaseModel):
    """Input schema for adding a counter/room/chair to a branch."""

    name: str = Field(..., min_length=2, max_length=80, examples=["Consultation Room 1"])
    counter_code: str = Field(..., pattern=CODE_PATTERN, examples=["RM-01"])


class CounterResponse(BaseModel):
    """Output schema for branch counter."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    branch_id: int
    name: str
    counter_code: str
    is_active: bool


class AmenityCreate(BaseModel):
    """Input schema for adding a waiting area amenity."""

    name: str = Field(..., min_length=2, max_length=80, examples=["Free Wi-Fi"])
    details: Optional[str] = Field(default=None, max_length=200)


class AmenityResponse(BaseModel):
    """Output schema for branch amenity."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    branch_id: int
    name: str
    details: Optional[str] = None
