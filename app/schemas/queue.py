"""Pydantic schemas for digital queues, token booking, live tracking, and staff management."""

from datetime import date, datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

PHONE_PATTERN = r"^\+?[0-9\-\s]{7,20}$"
PREFIX_PATTERN = r"^[A-Z]{1,4}$"


class QueueCreate(BaseModel):
    """Input schema to open/create a daily service queue at a branch."""

    branch_id: int = Field(..., gt=0)
    service_id: int = Field(..., gt=0)
    queue_date: date = Field(..., description="Calendar date of the queue")
    prefix: str = Field(default="A", pattern=PREFIX_PATTERN, examples=["A"])
    max_capacity: int = Field(default=150, ge=5, le=2000)


class QueueStatusUpdate(BaseModel):
    """Input schema for pausing, resuming, or closing a queue."""

    status: Literal["open", "paused", "closed"]
    reason: Optional[str] = Field(default=None, max_length=200)


class QueueResponse(BaseModel):
    """Output schema for a digital queue."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    branch_id: int
    service_id: int
    queue_date: date
    prefix: str
    current_serving_number: int
    last_issued_number: int
    max_capacity: int
    status: str
    created_at: datetime


class TokenBookRequest(BaseModel):
    """Input schema for a customer booking a queue token online."""

    queue_id: int = Field(..., gt=0)
    customer_name: str = Field(..., min_length=2, max_length=120, examples=["Bilal Ahmed"])
    customer_phone: Optional[str] = Field(default=None, pattern=PHONE_PATTERN)
    priority: int = Field(default=1, ge=1, le=3, description="1=normal, 2=priority, 3=urgent")
    notes: Optional[str] = Field(default=None, max_length=500)


class WalkInTokenRequest(BaseModel):
    """Input schema for staff issuing a kiosk/reception walk-in token."""

    queue_id: int = Field(..., gt=0)
    customer_name: str = Field(..., min_length=2, max_length=120)
    customer_phone: Optional[str] = Field(default=None, pattern=PHONE_PATTERN)
    kiosk_identifier: Optional[str] = Field(default="RECEPTION-01", max_length=60)
    is_senior_or_urgent: bool = False


class TokenCallRequest(BaseModel):
    """Input schema for staff calling/serving/completing a token."""

    counter_id: Optional[int] = Field(default=None, gt=0)
    notes: Optional[str] = Field(default=None, max_length=255)


class TokenTransferRequest(BaseModel):
    """Input schema for transferring a token to another queue or counter."""

    to_queue_id: int = Field(..., gt=0)
    to_counter_id: Optional[int] = Field(default=None, gt=0)
    reason: Optional[str] = Field(default=None, max_length=255)


class CheckInRequest(BaseModel):
    """Input schema for confirming customer arrival at the branch."""

    check_in_method: Literal["qr_scan", "kiosk", "staff_verified"] = "qr_scan"


class CheckInResponse(BaseModel):
    """Output schema for token check-in confirmation."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    token_id: int
    check_in_method: str
    checked_in_at: datetime


class TokenStatusHistoryResponse(BaseModel):
    """Output schema for a token state transition record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    token_id: int
    from_status: Optional[str] = None
    to_status: str
    reason: Optional[str] = None
    changed_at: datetime


class TokenResponse(BaseModel):
    """Output schema for a booked queue token."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    queue_id: int
    customer_id: Optional[int] = None
    assigned_staff_id: Optional[int] = None
    counter_id: Optional[int] = None
    token_number: int
    token_code: str
    customer_name: str
    customer_phone: Optional[str] = None
    booking_channel: str
    priority: int
    status: str
    estimated_wait_mins: int
    actual_wait_mins: Optional[int] = None
    called_at: Optional[datetime] = None
    serving_started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime


class TokenTrackingResponse(BaseModel):
    """Live customer tracking view showing queue position and dynamic ETA."""

    token_id: int
    token_code: str
    queue_id: int
    queue_status: str
    token_status: str
    current_serving_number: int
    tokens_ahead: int = Field(..., ge=0)
    estimated_wait_mins: int = Field(..., ge=0)
    ml_predicted_wait_mins: float = Field(..., ge=0)
    counter_name: Optional[str] = None
    history: List[TokenStatusHistoryResponse] = []
