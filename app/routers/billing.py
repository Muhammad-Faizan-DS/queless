"""SaaS subscription plans, upgrades, invoices, and payment methods router."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.dependencies import get_async_db, get_current_user, verify_business_manage_access
from app.models.identity import User
from app.models.billing import (
    BusinessSubscription,
    PaymentMethod,
    PaymentTransaction,
    PromoCoupon,
    SubscriptionInvoice,
    SubscriptionPlan,
)
from app.models.business import Business
from app.schemas.billing import (
    BusinessSubscriptionResponse,
    InvoiceResponse,
    PayInvoiceRequest,
    PaymentMethodCreate,
    PaymentMethodResponse,
    PaymentTransactionResponse,
    SubscriptionPlanResponse,
    SubscriptionSubscribeRequest,
)

router = APIRouter(prefix="/api/v1/billing", tags=["Subscriptions & Billing"])


@router.get(
    "/plans",
    response_model=List[SubscriptionPlanResponse],
    summary="List Monthly SaaS Subscription Plans",
    description="Returns Free Basic, Pro Monthly, and Enterprise Multi-Branch tiers with limits and feature flags.",
)
async def list_subscription_plans(
    db: AsyncSession = Depends(get_async_db),
) -> List[SubscriptionPlanResponse]:
    res = await db.execute(
        select(SubscriptionPlan)
        .options(selectinload(SubscriptionPlan.features))
        .where(SubscriptionPlan.is_active.is_(True))
        .order_by(SubscriptionPlan.monthly_price.asc())
    )
    return [SubscriptionPlanResponse.model_validate(p) for p in res.scalars().all()]


@router.post(
    "/businesses/{business_id}/subscribe",
    response_model=BusinessSubscriptionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Subscribe or Upgrade a Business Monthly Plan",
    description="Switches a business to a selected monthly plan, optionally applies a promo coupon, and issues an invoice for paid tiers.",
)
async def subscribe_business_plan(
    payload: SubscriptionSubscribeRequest,
    business: Business = Depends(verify_business_manage_access),
    db: AsyncSession = Depends(get_async_db),
) -> BusinessSubscriptionResponse:
    plan_res = await db.execute(
        select(SubscriptionPlan)
        .options(selectinload(SubscriptionPlan.features))
        .where(SubscriptionPlan.code == payload.plan_code, SubscriptionPlan.is_active.is_(True))
    )
    plan = plan_res.scalar_one_or_none()
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription plan not found")

    coupon = None
    discount_pct = 0
    if payload.coupon_code:
        coupon_res = await db.execute(
            select(PromoCoupon).where(PromoCoupon.code == payload.coupon_code, PromoCoupon.is_active.is_(True))
        )
        coupon = coupon_res.scalar_one_or_none()
        if coupon is None or coupon.times_redeemed >= coupon.max_redemptions:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or exhausted promo coupon")
        discount_pct = coupon.discount_percent
        coupon.times_redeemed += 1

    # Deactivate prior active subscriptions
    old_subs_res = await db.execute(
        select(BusinessSubscription).where(
            BusinessSubscription.business_id == business.id,
            BusinessSubscription.status == "active",
        )
    )
    for old in old_subs_res.scalars().all():
        old.status = "superseded"

    now = datetime.now(timezone.utc)
    sub = BusinessSubscription(
        business_id=business.id,
        plan_id=plan.id,
        coupon_id=coupon.id if coupon else None,
        status="active",
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
        auto_renew=payload.auto_renew,
    )
    db.add(sub)
    await db.flush()

    price = Decimal(str(plan.monthly_price))
    discount_amt = (price * Decimal(discount_pct) / Decimal(100)).quantize(Decimal("0.01"))
    due_amt = max(Decimal("0.00"), price - discount_amt)

    invoice = SubscriptionInvoice(
        subscription_id=sub.id,
        invoice_number=f"INV-{business.id}-{uuid.uuid4().hex[:8].upper()}",
        amount_due=float(due_amt),
        discount_amount=float(discount_amt),
        amount_paid=0.0 if due_amt > 0 else 0.0,
        status="paid" if due_amt == 0 else "pending",
        due_date=now + timedelta(days=7),
        paid_at=now if due_amt == 0 else None,
    )
    db.add(invoice)
    await db.commit()

    refreshed = await db.execute(
        select(BusinessSubscription)
        .options(selectinload(BusinessSubscription.plan).selectinload(SubscriptionPlan.features))
        .where(BusinessSubscription.id == sub.id)
    )
    return BusinessSubscriptionResponse.model_validate(refreshed.scalar_one())


@router.get(
    "/businesses/{business_id}/subscription",
    response_model=BusinessSubscriptionResponse,
    summary="Get Current Active Subscription for a Business",
)
async def get_business_subscription(
    business: Business = Depends(verify_business_manage_access),
    db: AsyncSession = Depends(get_async_db),
) -> BusinessSubscriptionResponse:
    res = await db.execute(
        select(BusinessSubscription)
        .options(selectinload(BusinessSubscription.plan).selectinload(SubscriptionPlan.features))
        .where(
            BusinessSubscription.business_id == business.id,
            BusinessSubscription.status == "active",
        )
        .order_by(BusinessSubscription.id.desc())
    )
    sub = res.scalars().first()
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active subscription found")
    return BusinessSubscriptionResponse.model_validate(sub)


@router.post(
    "/businesses/{business_id}/payment-methods",
    response_model=PaymentMethodResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Save a Payment Method for Monthly Billing",
)
async def add_payment_method(
    payload: PaymentMethodCreate,
    business: Business = Depends(verify_business_manage_access),
    db: AsyncSession = Depends(get_async_db),
) -> PaymentMethodResponse:
    if payload.is_default:
        existing_res = await db.execute(
            select(PaymentMethod).where(PaymentMethod.business_id == business.id, PaymentMethod.is_default.is_(True))
        )
        for pm in existing_res.scalars().all():
            pm.is_default = False

    pm = PaymentMethod(
        business_id=business.id,
        provider=payload.provider,
        brand=payload.brand,
        last4=payload.last4,
        exp_month=payload.exp_month,
        exp_year=payload.exp_year,
        is_default=payload.is_default,
    )
    db.add(pm)
    await db.commit()
    await db.refresh(pm)
    return PaymentMethodResponse.model_validate(pm)


@router.get(
    "/businesses/{business_id}/invoices",
    response_model=List[InvoiceResponse],
    summary="List Subscription Invoices for a Business",
)
async def list_business_invoices(
    business: Business = Depends(verify_business_manage_access),
    db: AsyncSession = Depends(get_async_db),
) -> List[InvoiceResponse]:
    res = await db.execute(
        select(SubscriptionInvoice)
        .join(BusinessSubscription, SubscriptionInvoice.subscription_id == BusinessSubscription.id)
        .where(BusinessSubscription.business_id == business.id)
        .order_by(SubscriptionInvoice.id.desc())
    )
    return [InvoiceResponse.model_validate(inv) for inv in res.scalars().all()]


@router.post(
    "/invoices/{invoice_id}/pay",
    response_model=PaymentTransactionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Pay a Pending Subscription Invoice",
)
async def pay_invoice(
    payload: PayInvoiceRequest,
    invoice_id: int = Path(..., gt=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> PaymentTransactionResponse:
    res = await db.execute(
        select(SubscriptionInvoice)
        .options(selectinload(SubscriptionInvoice.subscription).selectinload(BusinessSubscription.business))
        .where(SubscriptionInvoice.id == invoice_id)
    )
    invoice = res.scalar_one_or_none()
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")

    role_name = current_user.role.name if current_user.role else ""
    business = invoice.subscription.business if invoice.subscription else None
    if role_name != "super_admin" and (business is None or business.owner_id != current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the business owner or an administrator can pay this invoice",
        )

    if invoice.status == "paid":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Invoice is already paid")

    tx = PaymentTransaction(
        invoice_id=invoice.id,
        payment_method_id=payload.payment_method_id,
        amount=float(invoice.amount_due),
        currency="USD",
        gateway_reference=f"TXN-{uuid.uuid4().hex[:12].upper()}",
        status="succeeded",
    )
    invoice.amount_paid = float(invoice.amount_due)
    invoice.status = "paid"
    invoice.paid_at = datetime.now(timezone.utc)
    db.add(tx)
    await db.commit()
    await db.refresh(tx)
    return PaymentTransactionResponse.model_validate(tx)
