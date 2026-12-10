"""Pydantic schemas for customer feedback, notifications, analytics, and ML serving."""

from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class FeedbackCreate(BaseModel):
    """Input schema for submitting feedback on a completed token."""

    rating: int = Field(..., ge=1, le=5, description="Overall service rating (1-5)")
    wait_satisfaction: int = Field(..., ge=1, le=5, description="Satisfaction with wait time (1-5)")
    comment: Optional[str] = Field(default=None, max_length=1000)


class FeedbackResponse(BaseModel):
    """Output schema for customer feedback."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    token_id: int
    rating: int
    wait_satisfaction: int
    comment: Optional[str] = None
    created_at: datetime


class NotificationResponse(BaseModel):
    """Output schema for a dispatched notification."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: Optional[int] = None
    token_id: Optional[int] = None
    channel: str
    recipient: str
    message: str
    status: str
    sent_at: Optional[datetime] = None


class BranchAnalyticsSummary(BaseModel):
    """Aggregated operational KPIs for a single branch."""

    branch_id: int
    branch_name: str
    total_tokens: int = Field(..., ge=0)
    waiting_tokens: int = Field(..., ge=0)
    serving_tokens: int = Field(..., ge=0)
    completed_tokens: int = Field(..., ge=0)
    no_show_tokens: int = Field(..., ge=0)
    cancelled_tokens: int = Field(..., ge=0)
    avg_estimated_wait_mins: float = Field(..., ge=0)
    avg_rating: Optional[float] = Field(default=None, ge=1.0, le=5.0)


class MultiBranchAnalyticsResponse(BaseModel):
    """Premium multi-branch analytics overview for a business."""

    business_id: int
    business_name: str
    as_of_date: date
    total_branches: int
    total_tokens_across_branches: int
    overall_avg_wait_mins: float
    branches: List[BranchAnalyticsSummary]


class WaitTimePredictRequest(BaseModel):
    """Input feature payload for Week 13 ML wait-time prediction."""

    queue_length_ahead: int = Field(..., ge=0, le=500, examples=[6])
    active_counters: int = Field(..., ge=1, le=50, examples=[2])
    avg_service_duration_mins: float = Field(..., ge=2.0, le=240.0, examples=[15.0])
    hour_of_day: int = Field(..., ge=0, le=23, examples=[11])
    day_of_week: int = Field(..., ge=0, le=6, examples=[2])
    is_holiday_eve: bool = Field(default=False)
    token_id: Optional[int] = Field(default=None, gt=0, description="Optional token to associate prediction log with")


class WaitTimePredictResponse(BaseModel):
    """Output schema from the trained ML wait-time predictor."""

    predicted_wait_mins: float = Field(..., ge=0)
    confidence_interval_mins: List[float] = Field(..., min_length=2, max_length=2)
    model_version: str
    algorithm: str
    prediction_log_id: Optional[int] = None


class MLModelInfoResponse(BaseModel):
    """Output schema describing the active ML model in the registry."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    model_name: str
    version: str
    algorithm: str
    mae_minutes: float
    r2_score: float
    training_samples: int
    is_active: bool
    created_at: datetime
