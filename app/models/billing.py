"""SaaS subscription plans, features, invoices, and billing models (7 tables)."""

from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.models.mixins import TimestampMixin, utcnow

if TYPE_CHECKING:
    from app.models.business import Business


class SubscriptionPlan(TimestampMixin, Base):
    """Table 7: Monthly SaaS subscription tiers (Free Basic, Pro Monthly, Enterprise Multi-Branch)."""

    __tablename__ = "subscription_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    monthly_price: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False, default=0.0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    max_branches: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_staff: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    max_daily_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    analytics_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ml_prediction_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    features: Mapped[List["PlanFeature"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
    )
    subscriptions: Mapped[List["BusinessSubscription"]] = relationship(back_populates="plan")


class PlanFeature(TimestampMixin, Base):
    """Table 8: Granular feature flags/quotas attached to a subscription plan."""

    __tablename__ = "plan_features"
    __table_args__ = (UniqueConstraint("plan_id", "feature_key", name="uq_plan_feature_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("subscription_plans.id", ondelete="CASCADE"), nullable=False)
    feature_key: Mapped[str] = mapped_column(String(80), nullable=False)
    feature_value: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    plan: Mapped["SubscriptionPlan"] = relationship(back_populates="features")


class PromoCoupon(TimestampMixin, Base):
    """Table 9: Promotional discount coupons for paid monthly plans."""

    __tablename__ = "promo_coupons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    discount_percent: Mapped[int] = mapped_column(Integer, nullable=False)
    max_redemptions: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    times_redeemed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    subscriptions: Mapped[List["BusinessSubscription"]] = relationship(back_populates="coupon")


class BusinessSubscription(TimestampMixin, Base):
    """Table 10: Active or historical subscription binding a business to a plan."""

    __tablename__ = "business_subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("subscription_plans.id", ondelete="RESTRICT"), nullable=False)
    coupon_id: Mapped[Optional[int]] = mapped_column(ForeignKey("promo_coupons.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="active")
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    current_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    auto_renew: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    business: Mapped["Business"] = relationship(back_populates="subscriptions")
    plan: Mapped["SubscriptionPlan"] = relationship(back_populates="subscriptions")
    coupon: Mapped[Optional["PromoCoupon"]] = relationship(back_populates="subscriptions")
    invoices: Mapped[List["SubscriptionInvoice"]] = relationship(
        back_populates="subscription",
        cascade="all, delete-orphan",
    )


class PaymentMethod(TimestampMixin, Base):
    """Table 11: Saved billing payment methods for businesses."""

    __tablename__ = "payment_methods"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="stripe")
    brand: Mapped[str] = mapped_column(String(30), nullable=False)
    last4: Mapped[str] = mapped_column(String(4), nullable=False)
    exp_month: Mapped[int] = mapped_column(Integer, nullable=False)
    exp_year: Mapped[int] = mapped_column(Integer, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    business: Mapped["Business"] = relationship(back_populates="payment_methods")
    transactions: Mapped[List["PaymentTransaction"]] = relationship(back_populates="payment_method")


class SubscriptionInvoice(TimestampMixin, Base):
    """Table 12: Monthly invoices generated for business subscriptions."""

    __tablename__ = "subscription_invoices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("business_subscriptions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invoice_number: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    amount_due: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    discount_amount: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False, default=0.0)
    amount_paid: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    due_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    subscription: Mapped["BusinessSubscription"] = relationship(back_populates="invoices")
    transactions: Mapped[List["PaymentTransaction"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
    )


class PaymentTransaction(TimestampMixin, Base):
    """Table 13: Payment transaction attempts & gateway receipts."""

    __tablename__ = "payment_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    invoice_id: Mapped[int] = mapped_column(
        ForeignKey("subscription_invoices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    payment_method_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("payment_methods.id", ondelete="SET NULL"),
        nullable=True,
    )
    amount: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    gateway_reference: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="succeeded")

    invoice: Mapped["SubscriptionInvoice"] = relationship(back_populates="transactions")
    payment_method: Mapped[Optional["PaymentMethod"]] = relationship(back_populates="transactions")
