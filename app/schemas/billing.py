"""Pydantic schemas for SaaS subscription plans, invoices, and payment transactions."""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class PlanFeatureResponse(BaseModel):
    """Output schema for a plan feature flag."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    feature_key: str
    feature_value: str
    description: Optional[str] = None


class SubscriptionPlanResponse(BaseModel):
    """Output schema for a QueueLess SaaS subscription plan."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: Optional[str] = None
    monthly_price: Decimal
    currency: str
    max_branches: int
    max_staff: int
    max_daily_tokens: int
    analytics_enabled: bool
    ml_prediction_enabled: bool
    features: List[PlanFeatureResponse] = []


class SubscriptionSubscribeRequest(BaseModel):
    """Input schema to subscribe or upgrade a business plan."""

    plan_code: str = Field(..., min_length=2, max_length=40, examples=["pro_monthly"])
    coupon_code: Optional[str] = Field(default=None, min_length=3, max_length=40)
    auto_renew: bool = True


class BusinessSubscriptionResponse(BaseModel):
    """Output schema for active business subscription."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    business_id: int
    plan_id: int
    status: str
    current_period_start: datetime
    current_period_end: datetime
    auto_renew: bool
    plan: SubscriptionPlanResponse


class PaymentMethodCreate(BaseModel):
    """Input schema to save a masked billing card."""

    provider: str = Field(default="stripe", min_length=2, max_length=40)
    brand: str = Field(..., min_length=2, max_length=30, examples=["visa"])
    last4: str = Field(..., pattern=r"^[0-9]{4}$", examples=["4242"])
    exp_month: int = Field(..., ge=1, le=12)
    exp_year: int = Field(..., ge=2025, le=2050)
    is_default: bool = True


class PaymentMethodResponse(BaseModel):
    """Output schema for saved payment method."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    business_id: int
    provider: str
    brand: str
    last4: str
    exp_month: int
    exp_year: int
    is_default: bool


class InvoiceResponse(BaseModel):
    """Output schema for a subscription invoice."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    subscription_id: int
    invoice_number: str
    amount_due: Decimal
    discount_amount: Decimal
    amount_paid: Decimal
    status: str
    due_date: datetime
    paid_at: Optional[datetime] = None


class PayInvoiceRequest(BaseModel):
    """Input schema to pay an open invoice."""

    payment_method_id: Optional[int] = Field(default=None, gt=0)


class PaymentTransactionResponse(BaseModel):
    """Output schema for a payment gateway transaction."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    invoice_id: int
    payment_method_id: Optional[int] = None
    amount: Decimal
    currency: str
    gateway_reference: str
    status: str
    created_at: datetime
