"""Businesses, branches, working hours, holidays, counters, and amenities router."""

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import (
    PaginationParams,
    get_active_subscription,
    get_async_db,
    get_branch_or_404,
    get_business_or_404,
    require_roles,
    verify_branch_staff_access,
    verify_business_manage_access,
)
from app.models.billing import BusinessSubscription, SubscriptionPlan
from app.models.business import (
    Branch,
    BranchAmenity,
    BranchCounter,
    BranchHoliday,
    BranchWorkingHour,
    Business,
    BusinessCategory,
    BusinessSetting,
)
from app.models.identity import User
from app.schemas.business import (
    AmenityCreate,
    AmenityResponse,
    BranchCreate,
    BranchResponse,
    BranchUpdate,
    BusinessCategoryResponse,
    BusinessCreate,
    BusinessResponse,
    BusinessSettingResponse,
    BusinessSettingUpdate,
    BusinessUpdate,
    CounterCreate,
    CounterResponse,
    HolidayCreate,
    HolidayResponse,
    WorkingHourResponse,
    WorkingHoursBatchRequest,
)
from app.schemas.common import PaginatedResponse
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/api/v1/businesses", tags=["Businesses & Branches"])


@router.get(
    "/categories",
    response_model=List[BusinessCategoryResponse],
    summary="List Supported Business Categories",
    description="Returns industry categories such as Clinics, Salons, Laboratories, Repair Shops, and Service Centers.",
)
async def list_business_categories(
    db: AsyncSession = Depends(get_async_db),
) -> List[BusinessCategoryResponse]:
    res = await db.execute(select(BusinessCategory).order_by(BusinessCategory.name))
    return [BusinessCategoryResponse.model_validate(c) for c in res.scalars().all()]


@router.post(
    "",
    response_model=BusinessResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a New Business",
    description="Registers a business on QueueLess, initializes default queue settings, and enrolls it on the Free Basic monthly plan.",
)
async def create_business(
    payload: BusinessCreate,
    current_user: User = Depends(require_roles("business_owner")),
    db: AsyncSession = Depends(get_async_db),
) -> BusinessResponse:
    cat = await db.execute(select(BusinessCategory).where(BusinessCategory.id == payload.category_id))
    if cat.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business category not found")

    dup = await db.execute(select(Business).where(Business.slug == payload.slug))
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Business slug already taken")

    business = Business(
        name=payload.name,
        slug=payload.slug,
        category_id=payload.category_id,
        owner_id=current_user.id,
        email=payload.email.lower(),
        phone=payload.phone,
        website=payload.website,
        description=payload.description,
    )
    db.add(business)
    await db.flush()

    db.add(BusinessSetting(business_id=business.id))

    # Automatically enroll new businesses in the Free Basic plan
    free_plan_res = await db.execute(select(SubscriptionPlan).where(SubscriptionPlan.code == "free_basic"))
    free_plan = free_plan_res.scalar_one_or_none()
    if free_plan is not None:
        now = datetime.now(timezone.utc)
        db.add(
            BusinessSubscription(
                business_id=business.id,
                plan_id=free_plan.id,
                status="active",
                current_period_start=now,
                current_period_end=now + timedelta(days=30),
                auto_renew=True,
            )
        )

    await record_audit_log(
        db,
        actor_user_id=current_user.id,
        action="business_created",
        resource_type="business",
        resource_id=str(business.id),
        details=f"Created business {business.name}",
    )
    await db.commit()
    await db.refresh(business)
    return BusinessResponse.model_validate(business)


@router.get(
    "",
    response_model=PaginatedResponse[BusinessResponse],
    summary="Search & List Registered Businesses",
)
async def list_businesses(
    category_id: Optional[int] = Query(default=None, gt=0, description="Filter by industry category ID"),
    search: Optional[str] = Query(default=None, min_length=1, max_length=100, description="Search by business name"),
    active_only: bool = Query(default=True, description="Only show active businesses"),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_async_db),
) -> PaginatedResponse[BusinessResponse]:
    stmt = select(Business)
    count_stmt = select(func.count(Business.id))

    if active_only:
        stmt = stmt.where(Business.is_active.is_(True))
        count_stmt = count_stmt.where(Business.is_active.is_(True))
    if category_id is not None:
        stmt = stmt.where(Business.category_id == category_id)
        count_stmt = count_stmt.where(Business.category_id == category_id)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(Business.name.ilike(pattern))
        count_stmt = count_stmt.where(Business.name.ilike(pattern))

    total = (await db.execute(count_stmt)).scalar_one()
    res = await db.execute(stmt.order_by(Business.id).offset(pagination.skip).limit(pagination.limit))
    items = [BusinessResponse.model_validate(b) for b in res.scalars().all()]
    return PaginatedResponse(total=total, skip=pagination.skip, limit=pagination.limit, items=items)


@router.get(
    "/{business_id}",
    response_model=BusinessResponse,
    summary="Get Business Details",
)
async def get_business(business: Business = Depends(get_business_or_404)) -> BusinessResponse:
    return BusinessResponse.model_validate(business)


@router.patch(
    "/{business_id}",
    response_model=BusinessResponse,
    summary="Update Business Profile",
)
async def update_business(
    payload: BusinessUpdate,
    business: Business = Depends(verify_business_manage_access),
    db: AsyncSession = Depends(get_async_db),
) -> BusinessResponse:
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(business, field, value)
    await db.commit()
    await db.refresh(business)
    return BusinessResponse.model_validate(business)


@router.delete(
    "/{business_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Deactivate/Delete Business",
)
async def delete_business(
    business: Business = Depends(verify_business_manage_access),
    current_user: User = Depends(require_roles("business_owner")),
    db: AsyncSession = Depends(get_async_db),
) -> None:
    if business.owner_id != current_user.id and current_user.role.name != "super_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the business owner can delete a business")
    await db.delete(business)
    await db.commit()


@router.get(
    "/{business_id}/settings",
    response_model=BusinessSettingResponse,
    summary="Get Business Queue Policy Settings",
)
async def get_business_settings(
    business: Business = Depends(get_business_or_404),
    db: AsyncSession = Depends(get_async_db),
) -> BusinessSettingResponse:
    res = await db.execute(select(BusinessSetting).where(BusinessSetting.business_id == business.id))
    setting = res.scalar_one_or_none()
    if setting is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business settings not found")
    return BusinessSettingResponse.model_validate(setting)


@router.patch(
    "/{business_id}/settings",
    response_model=BusinessSettingResponse,
    summary="Update Business Queue Policy Settings",
)
async def update_business_settings(
    payload: BusinessSettingUpdate,
    business: Business = Depends(verify_business_manage_access),
    db: AsyncSession = Depends(get_async_db),
) -> BusinessSettingResponse:
    res = await db.execute(select(BusinessSetting).where(BusinessSetting.business_id == business.id))
    setting = res.scalar_one_or_none()
    if setting is None:
        setting = BusinessSetting(business_id=business.id)
        db.add(setting)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(setting, field, value)
    await db.commit()
    await db.refresh(setting)
    return BusinessSettingResponse.model_validate(setting)


@router.post(
    "/{business_id}/branches",
    response_model=BranchResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a Physical Branch",
    description="Creates a branch for the business. Enforces the active subscription plan's `max_branches` quota.",
)
async def create_branch(
    payload: BranchCreate,
    business: Business = Depends(verify_business_manage_access),
    db: AsyncSession = Depends(get_async_db),
) -> BranchResponse:
    sub = await get_active_subscription(business.id, db)
    if sub and sub.plan:
        branch_count = (
            await db.execute(select(func.count(Branch.id)).where(Branch.business_id == business.id))
        ).scalar_one()
        if branch_count >= sub.plan.max_branches:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Current '{sub.plan.name}' plan allows up to {sub.plan.max_branches} branch(es). Upgrade your monthly subscription to add more branches.",
            )

    dup = await db.execute(
        select(Branch).where(Branch.business_id == business.id, Branch.code == payload.code)
    )
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Branch code already exists in this business")

    branch = Branch(
        business_id=business.id,
        name=payload.name,
        code=payload.code,
        address_line=payload.address_line,
        city=payload.city,
        country=payload.country,
        phone=payload.phone,
    )
    db.add(branch)
    await db.commit()
    await db.refresh(branch)
    return BranchResponse.model_validate(branch)


@router.get(
    "/{business_id}/branches",
    response_model=List[BranchResponse],
    summary="List Branches of a Business",
)
async def list_branches(
    city: Optional[str] = Query(default=None, description="Filter branches by city"),
    business: Business = Depends(get_business_or_404),
    db: AsyncSession = Depends(get_async_db),
) -> List[BranchResponse]:
    stmt = select(Branch).where(Branch.business_id == business.id)
    if city:
        stmt = stmt.where(Branch.city.ilike(f"%{city.strip()}%"))
    res = await db.execute(stmt.order_by(Branch.id))
    return [BranchResponse.model_validate(b) for b in res.scalars().all()]


@router.patch(
    "/branches/{branch_id}",
    response_model=BranchResponse,
    summary="Update Branch Information",
)
async def update_branch(
    payload: BranchUpdate,
    branch: Branch = Depends(verify_branch_staff_access),
    db: AsyncSession = Depends(get_async_db),
) -> BranchResponse:
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(branch, field, value)
    await db.commit()
    await db.refresh(branch)
    return BranchResponse.model_validate(branch)


@router.put(
    "/branches/{branch_id}/working-hours",
    response_model=List[WorkingHourResponse],
    summary="Configure Weekly Branch Working Hours",
)
async def upsert_branch_working_hours(
    payload: WorkingHoursBatchRequest,
    branch: Branch = Depends(verify_branch_staff_access),
    db: AsyncSession = Depends(get_async_db),
) -> List[WorkingHourResponse]:
    existing_res = await db.execute(
        select(BranchWorkingHour).where(BranchWorkingHour.branch_id == branch.id)
    )
    by_day = {row.day_of_week: row for row in existing_res.scalars().all()}

    for item in payload.hours:
        if item.day_of_week in by_day:
            row = by_day[item.day_of_week]
            row.open_time = item.open_time
            row.close_time = item.close_time
            row.is_closed = item.is_closed
        else:
            db.add(
                BranchWorkingHour(
                    branch_id=branch.id,
                    day_of_week=item.day_of_week,
                    open_time=item.open_time,
                    close_time=item.close_time,
                    is_closed=item.is_closed,
                )
            )
    await db.commit()

    refreshed = await db.execute(
        select(BranchWorkingHour)
        .where(BranchWorkingHour.branch_id == branch.id)
        .order_by(BranchWorkingHour.day_of_week)
    )
    return [WorkingHourResponse.model_validate(h) for h in refreshed.scalars().all()]


@router.get(
    "/branches/{branch_id}/working-hours",
    response_model=List[WorkingHourResponse],
    summary="Get Branch Working Hours",
)
async def get_branch_working_hours(
    branch: Branch = Depends(get_branch_or_404),
    db: AsyncSession = Depends(get_async_db),
) -> List[WorkingHourResponse]:
    res = await db.execute(
        select(BranchWorkingHour)
        .where(BranchWorkingHour.branch_id == branch.id)
        .order_by(BranchWorkingHour.day_of_week)
    )
    return [WorkingHourResponse.model_validate(h) for h in res.scalars().all()]


@router.post(
    "/branches/{branch_id}/holidays",
    response_model=HolidayResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add Branch Holiday Closure",
)
async def add_branch_holiday(
    payload: HolidayCreate,
    branch: Branch = Depends(verify_branch_staff_access),
    db: AsyncSession = Depends(get_async_db),
) -> HolidayResponse:
    dup = await db.execute(
        select(BranchHoliday).where(
            BranchHoliday.branch_id == branch.id,
            BranchHoliday.holiday_date == payload.holiday_date,
        )
    )
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Holiday already scheduled for this date")

    holiday = BranchHoliday(branch_id=branch.id, holiday_date=payload.holiday_date, reason=payload.reason)
    db.add(holiday)
    await db.commit()
    await db.refresh(holiday)
    return HolidayResponse.model_validate(holiday)


@router.post(
    "/branches/{branch_id}/counters",
    response_model=CounterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add Service Counter / Room / Bay to Branch",
)
async def create_branch_counter(
    payload: CounterCreate,
    branch: Branch = Depends(verify_branch_staff_access),
    db: AsyncSession = Depends(get_async_db),
) -> CounterResponse:
    dup = await db.execute(
        select(BranchCounter).where(
            BranchCounter.branch_id == branch.id,
            BranchCounter.counter_code == payload.counter_code,
        )
    )
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Counter code already exists at this branch")

    counter = BranchCounter(branch_id=branch.id, name=payload.name, counter_code=payload.counter_code)
    db.add(counter)
    await db.commit()
    await db.refresh(counter)
    return CounterResponse.model_validate(counter)


@router.get(
    "/branches/{branch_id}/counters",
    response_model=List[CounterResponse],
    summary="List Branch Service Counters",
)
async def list_branch_counters(
    branch: Branch = Depends(get_branch_or_404),
    db: AsyncSession = Depends(get_async_db),
) -> List[CounterResponse]:
    res = await db.execute(select(BranchCounter).where(BranchCounter.branch_id == branch.id).order_by(BranchCounter.id))
    return [CounterResponse.model_validate(c) for c in res.scalars().all()]


@router.post(
    "/branches/{branch_id}/amenities",
    response_model=AmenityResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add Waiting Area Amenity to Branch",
)
async def create_branch_amenity(
    payload: AmenityCreate,
    branch: Branch = Depends(verify_branch_staff_access),
    db: AsyncSession = Depends(get_async_db),
) -> AmenityResponse:
    dup = await db.execute(
        select(BranchAmenity).where(BranchAmenity.branch_id == branch.id, BranchAmenity.name == payload.name)
    )
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Amenity already added to this branch")

    amenity = BranchAmenity(branch_id=branch.id, name=payload.name, details=payload.details)
    db.add(amenity)
    await db.commit()
    await db.refresh(amenity)
    return AmenityResponse.model_validate(amenity)


@router.get(
    "/{business_id}/dashboard-summary",
    summary="Aggregated Workspace Dashboard Summary",
    description="Returns branches, services, active subscription, queues, tokens, and 7-day daily metrics in a single request to avoid N+1 frontend waterfalls.",
)
async def get_business_dashboard_summary(
    business_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_async_db),
) -> dict[str, object]:
    from sqlalchemy.orm import selectinload

    from app.models.analytics_ml import DailyBranchMetric
    from app.models.billing import BusinessSubscription, SubscriptionPlan
    from app.models.operations import Service, ServiceCategory
    from app.models.queue import Queue, QueueToken
    from app.schemas.billing import BusinessSubscriptionResponse
    from app.schemas.operations import ServiceResponse
    from app.schemas.queue import QueueResponse, TokenResponse

    biz_res = await db.execute(select(Business).where(Business.id == business_id))
    business = biz_res.scalar_one_or_none()
    if business is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business not found")

    branches_res = await db.execute(select(Branch).where(Branch.business_id == business.id).order_by(Branch.id))
    branches = branches_res.scalars().all()
    branch_ids = [b.id for b in branches]

    services_res = await db.execute(
        select(Service)
        .join(ServiceCategory, Service.category_id == ServiceCategory.id)
        .where(ServiceCategory.business_id == business.id)
        .order_by(Service.id)
        .limit(100)
    )
    services = services_res.scalars().all()

    sub_res = await db.execute(
        select(BusinessSubscription)
        .options(selectinload(BusinessSubscription.plan).selectinload(SubscriptionPlan.features))
        .where(
            BusinessSubscription.business_id == business.id,
            BusinessSubscription.status == "active",
        )
        .order_by(BusinessSubscription.id.desc())
    )
    active_sub = sub_res.scalars().first()

    queues = []
    tokens = []
    daily_metrics = []
    if branch_ids:
        q_res = await db.execute(
            select(Queue).where(Queue.branch_id.in_(branch_ids)).order_by(Queue.id.desc()).limit(100)
        )
        queues = q_res.scalars().all()
        q_ids = [q.id for q in queues]
        if q_ids:
            t_res = await db.execute(
                select(QueueToken)
                .where(QueueToken.queue_id.in_(q_ids))
                .order_by(QueueToken.priority.desc(), QueueToken.token_number.asc())
                .limit(200)
            )
            tokens = t_res.scalars().all()

        dm_res = await db.execute(
            select(DailyBranchMetric)
            .where(DailyBranchMetric.branch_id == branch_ids[0])
            .order_by(DailyBranchMetric.metric_date.asc())
            .limit(14)
        )
        daily_metrics = [
            {
                "metric_date": m.metric_date.isoformat(),
                "total_tokens": m.total_tokens,
                "completed_tokens": m.completed_tokens,
                "no_show_tokens": m.no_show_tokens,
                "cancelled_tokens": m.cancelled_tokens,
                "avg_wait_mins": m.avg_wait_mins,
                "avg_rating": m.avg_rating,
            }
            for m in dm_res.scalars().all()
        ]

    return {
        "business": BusinessResponse.model_validate(business).model_dump(mode="json"),
        "branches": [BranchResponse.model_validate(b).model_dump(mode="json") for b in branches],
        "services": [ServiceResponse.model_validate(s).model_dump(mode="json") for s in services],
        "subscription": BusinessSubscriptionResponse.model_validate(active_sub).model_dump(mode="json")
        if active_sub
        else None,
        "queues": [QueueResponse.model_validate(q).model_dump(mode="json") for q in queues],
        "tokens": [TokenResponse.model_validate(t).model_dump(mode="json") for t in tokens],
        "daily_metrics": daily_metrics,
    }
