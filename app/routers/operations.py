"""Services, branch offerings, staff profiles, skills, and shifts router."""

from datetime import date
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
    verify_branch_staff_access,
    verify_business_manage_access,
)
from app.models.business import Branch, Business
from app.models.identity import User
from app.models.operations import (
    BranchService,
    Service,
    ServiceCategory,
    StaffBranchAssignment,
    StaffProfile,
    StaffServiceSkill,
    StaffShift,
)
from app.schemas.common import PaginatedResponse
from app.schemas.operations import (
    BranchServiceAssign,
    BranchServiceResponse,
    ServiceCategoryCreate,
    ServiceCategoryResponse,
    ServiceCreate,
    ServiceResponse,
    ServiceUpdate,
    StaffCreate,
    StaffResponse,
    StaffShiftCreate,
    StaffShiftResponse,
    StaffSkillAssign,
    StaffSkillResponse,
    StaffUpdate,
)

router = APIRouter(prefix="/api/v1/operations", tags=["Services & Staff"])


@router.post(
    "/businesses/{business_id}/service-categories",
    response_model=ServiceCategoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a Service Category",
)
async def create_service_category(
    payload: ServiceCategoryCreate,
    business: Business = Depends(verify_business_manage_access),
    db: AsyncSession = Depends(get_async_db),
) -> ServiceCategoryResponse:
    dup = await db.execute(
        select(ServiceCategory).where(
            ServiceCategory.business_id == business.id,
            ServiceCategory.name == payload.name,
        )
    )
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Service category already exists")

    cat = ServiceCategory(business_id=business.id, name=payload.name, description=payload.description)
    db.add(cat)
    await db.commit()
    await db.refresh(cat)
    return ServiceCategoryResponse.model_validate(cat)


@router.get(
    "/businesses/{business_id}/service-categories",
    response_model=List[ServiceCategoryResponse],
    summary="List Service Categories for a Business",
)
async def list_service_categories(
    business: Business = Depends(get_business_or_404),
    db: AsyncSession = Depends(get_async_db),
) -> List[ServiceCategoryResponse]:
    res = await db.execute(
        select(ServiceCategory).where(ServiceCategory.business_id == business.id).order_by(ServiceCategory.name)
    )
    return [ServiceCategoryResponse.model_validate(c) for c in res.scalars().all()]


@router.post(
    "/businesses/{business_id}/services",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a Bookable Service",
)
async def create_service(
    payload: ServiceCreate,
    business: Business = Depends(verify_business_manage_access),
    db: AsyncSession = Depends(get_async_db),
) -> ServiceResponse:
    cat_res = await db.execute(
        select(ServiceCategory).where(
            ServiceCategory.id == payload.category_id,
            ServiceCategory.business_id == business.id,
        )
    )
    if cat_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service category not found for this business")

    svc = Service(
        category_id=payload.category_id,
        name=payload.name,
        code=payload.code,
        description=payload.description,
        avg_duration_mins=payload.avg_duration_mins,
        buffer_mins=payload.buffer_mins,
        price=float(payload.price),
    )
    db.add(svc)
    await db.commit()
    await db.refresh(svc)
    return ServiceResponse.model_validate(svc)


@router.get(
    "/businesses/{business_id}/services",
    response_model=PaginatedResponse[ServiceResponse],
    summary="List Services Offered by a Business",
)
async def list_business_services(
    category_id: Optional[int] = Query(default=None, gt=0, description="Filter by service category ID"),
    active_only: bool = Query(default=True, description="Filter to active services"),
    business: Business = Depends(get_business_or_404),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_async_db),
) -> PaginatedResponse[ServiceResponse]:
    stmt = (
        select(Service)
        .join(ServiceCategory, Service.category_id == ServiceCategory.id)
        .where(ServiceCategory.business_id == business.id)
    )
    count_stmt = (
        select(func.count(Service.id))
        .join(ServiceCategory, Service.category_id == ServiceCategory.id)
        .where(ServiceCategory.business_id == business.id)
    )

    if category_id is not None:
        stmt = stmt.where(Service.category_id == category_id)
        count_stmt = count_stmt.where(Service.category_id == category_id)
    if active_only:
        stmt = stmt.where(Service.is_active.is_(True))
        count_stmt = count_stmt.where(Service.is_active.is_(True))

    total = (await db.execute(count_stmt)).scalar_one()
    res = await db.execute(stmt.order_by(Service.id).offset(pagination.skip).limit(pagination.limit))
    items = [ServiceResponse.model_validate(s) for s in res.scalars().all()]
    return PaginatedResponse(total=total, skip=pagination.skip, limit=pagination.limit, items=items)


@router.patch(
    "/services/{service_id}",
    response_model=ServiceResponse,
    summary="Update Service Details",
)
async def update_service(
    payload: ServiceUpdate,
    service_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_async_db),
) -> ServiceResponse:
    res = await db.execute(select(Service).where(Service.id == service_id))
    svc = res.scalar_one_or_none()
    if svc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        if field == "price" and value is not None:
            value = float(value)
        setattr(svc, field, value)
    await db.commit()
    await db.refresh(svc)
    return ServiceResponse.model_validate(svc)


@router.post(
    "/branches/{branch_id}/services",
    response_model=BranchServiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Enable a Service at a Branch",
)
async def assign_service_to_branch(
    payload: BranchServiceAssign,
    branch: Branch = Depends(verify_branch_staff_access),
    db: AsyncSession = Depends(get_async_db),
) -> BranchServiceResponse:
    svc_res = await db.execute(
        select(Service)
        .join(ServiceCategory, Service.category_id == ServiceCategory.id)
        .where(Service.id == payload.service_id, ServiceCategory.business_id == branch.business_id)
    )
    if svc_res.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found for this branch's business",
        )

    dup = await db.execute(
        select(BranchService).where(
            BranchService.branch_id == branch.id,
            BranchService.service_id == payload.service_id,
        )
    )
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Service already enabled at this branch")

    bs = BranchService(
        branch_id=branch.id,
        service_id=payload.service_id,
        custom_duration_mins=payload.custom_duration_mins,
        custom_price=float(payload.custom_price) if payload.custom_price is not None else None,
        is_available=payload.is_available,
    )
    db.add(bs)
    await db.commit()
    await db.refresh(bs)
    return BranchServiceResponse.model_validate(bs)


@router.get(
    "/branches/{branch_id}/services",
    response_model=List[BranchServiceResponse],
    summary="List Services Available at a Branch",
)
async def list_branch_services(
    branch: Branch = Depends(get_branch_or_404),
    db: AsyncSession = Depends(get_async_db),
) -> List[BranchServiceResponse]:
    res = await db.execute(select(BranchService).where(BranchService.branch_id == branch.id))
    return [BranchServiceResponse.model_validate(bs) for bs in res.scalars().all()]


@router.post(
    "/businesses/{business_id}/staff",
    response_model=StaffResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Onboard a Staff Member",
    description="Assigns an existing user as staff for the business and links them to a branch. Enforces the subscription plan's `max_staff` limit.",
)
async def create_staff_member(
    payload: StaffCreate,
    business: Business = Depends(verify_business_manage_access),
    db: AsyncSession = Depends(get_async_db),
) -> StaffResponse:
    sub = await get_active_subscription(business.id, db)
    if sub and sub.plan:
        staff_count = (
            await db.execute(select(func.count(StaffProfile.id)).where(StaffProfile.business_id == business.id))
        ).scalar_one()
        if staff_count >= sub.plan.max_staff:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Current '{sub.plan.name}' plan allows up to {sub.plan.max_staff} staff member(s). Upgrade your plan to onboard more staff.",
            )

    user_res = await db.execute(select(User).where(User.id == payload.user_id))
    if user_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    existing_staff = await db.execute(select(StaffProfile).where(StaffProfile.user_id == payload.user_id))
    if existing_staff.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="User already has a staff profile")

    branch_res = await db.execute(
        select(Branch).where(Branch.id == payload.branch_id, Branch.business_id == business.id)
    )
    if branch_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Branch not found in this business")

    staff = StaffProfile(
        user_id=payload.user_id,
        business_id=business.id,
        employee_code=payload.employee_code,
        job_title=payload.job_title,
        bio=payload.bio,
    )
    db.add(staff)
    await db.flush()

    db.add(
        StaffBranchAssignment(
            staff_id=staff.id,
            branch_id=payload.branch_id,
            default_counter_id=payload.default_counter_id,
            is_primary=True,
        )
    )
    await db.commit()
    await db.refresh(staff)
    return StaffResponse.model_validate(staff)


@router.get(
    "/businesses/{business_id}/staff",
    response_model=List[StaffResponse],
    summary="List Staff Members in a Business",
)
async def list_business_staff(
    business: Business = Depends(get_business_or_404),
    db: AsyncSession = Depends(get_async_db),
) -> List[StaffResponse]:
    res = await db.execute(select(StaffProfile).where(StaffProfile.business_id == business.id).order_by(StaffProfile.id))
    return [StaffResponse.model_validate(s) for s in res.scalars().all()]


@router.patch(
    "/staff/{staff_id}",
    response_model=StaffResponse,
    summary="Update Staff Profile",
)
async def update_staff_profile(
    payload: StaffUpdate,
    staff_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_async_db),
) -> StaffResponse:
    res = await db.execute(select(StaffProfile).where(StaffProfile.id == staff_id))
    staff = res.scalar_one_or_none()
    if staff is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff profile not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(staff, field, value)
    await db.commit()
    await db.refresh(staff)
    return StaffResponse.model_validate(staff)


@router.post(
    "/staff/{staff_id}/skills",
    response_model=StaffSkillResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Assign Service Skill to Staff",
)
async def assign_staff_skill(
    payload: StaffSkillAssign,
    staff_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_async_db),
) -> StaffSkillResponse:
    staff_res = await db.execute(select(StaffProfile).where(StaffProfile.id == staff_id))
    if staff_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff profile not found")

    dup = await db.execute(
        select(StaffServiceSkill).where(
            StaffServiceSkill.staff_id == staff_id,
            StaffServiceSkill.service_id == payload.service_id,
        )
    )
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Skill already assigned to staff member")

    skill = StaffServiceSkill(
        staff_id=staff_id,
        service_id=payload.service_id,
        proficiency_level=payload.proficiency_level,
    )
    db.add(skill)
    await db.commit()
    await db.refresh(skill)
    return StaffSkillResponse.model_validate(skill)


@router.post(
    "/staff/{staff_id}/shifts",
    response_model=StaffShiftResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Schedule a Staff Shift",
)
async def create_staff_shift(
    payload: StaffShiftCreate,
    staff_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_async_db),
) -> StaffShiftResponse:
    staff_res = await db.execute(select(StaffProfile).where(StaffProfile.id == staff_id))
    if staff_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff profile not found")

    shift = StaffShift(
        staff_id=staff_id,
        branch_id=payload.branch_id,
        shift_date=payload.shift_date,
        start_time=payload.start_time,
        end_time=payload.end_time,
        status=payload.status,
    )
    db.add(shift)
    await db.commit()
    await db.refresh(shift)
    return StaffShiftResponse.model_validate(shift)


@router.get(
    "/staff/{staff_id}/shifts",
    response_model=List[StaffShiftResponse],
    summary="List Shifts for a Staff Member",
)
async def list_staff_shifts(
    staff_id: int = Path(..., gt=0),
    shift_date: Optional[date] = Query(default=None, description="Optional filter by shift date"),
    db: AsyncSession = Depends(get_async_db),
) -> List[StaffShiftResponse]:
    stmt = select(StaffShift).where(StaffShift.staff_id == staff_id)
    if shift_date is not None:
        stmt = stmt.where(StaffShift.shift_date == shift_date)
    res = await db.execute(stmt.order_by(StaffShift.shift_date, StaffShift.start_time))
    return [StaffShiftResponse.model_validate(s) for s in res.scalars().all()]
