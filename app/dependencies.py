"""Centralized FastAPI Dependency Injection (`Depends`) providers."""

from collections.abc import Callable
from typing import Optional

from fastapi import Depends, HTTPException, Path, Query, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import decode_token
from app.db.database import get_async_db, get_sync_db
from app.models.billing import BusinessSubscription
from app.models.business import Branch, Business
from app.models.identity import User
from app.models.operations import StaffBranchAssignment, StaffProfile

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token")
optional_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)


class PaginationParams:
    """Reusable pagination dependency injected across list endpoints."""

    def __init__(
        self,
        skip: int = Query(default=0, ge=0, description="Number of records to skip"),
        limit: int = Query(default=20, ge=1, le=200, description="Maximum number of records to return"),
    ) -> None:
        self.skip = skip
        self.limit = limit


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_async_db),
) -> User:
    """Decode Bearer JWT and return the active authenticated User."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            raise credentials_exception
        user_id_str = payload.get("sub")
        if user_id_str is None:
            raise credentials_exception
        user_id = int(user_id_str)
    except (JWTError, ValueError):
        raise credentials_exception

    stmt = (
        select(User)
        .options(selectinload(User.role), selectinload(User.staff_profile), selectinload(User.customer_profile))
        .where(User.id == user_id)
    )
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise credentials_exception
    return user


async def get_current_user_optional(
    token: Optional[str] = Depends(optional_oauth2_scheme),
    db: AsyncSession = Depends(get_async_db),
) -> Optional[User]:
    """Return authenticated User when a valid Bearer token is provided, else None."""
    if not token:
        return None
    try:
        return await get_current_user(token=token, db=db)
    except HTTPException:
        return None


def require_roles(*allowed_roles: str) -> Callable[..., User]:
    """Dependency factory enforcing RBAC roles on protected endpoints."""

    async def _role_checker(current_user: User = Depends(get_current_user)) -> User:
        role_name = current_user.role.name if current_user.role else ""
        if role_name not in allowed_roles and role_name != "super_admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Required role: {', '.join(allowed_roles)}",
            )
        return current_user

    return _role_checker


async def get_business_or_404(
    business_id: int = Path(..., gt=0, description="Unique business ID"),
    db: AsyncSession = Depends(get_async_db),
) -> Business:
    """Resolve a Business by ID or raise 404."""
    result = await db.execute(select(Business).where(Business.id == business_id))
    business = result.scalar_one_or_none()
    if business is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business not found")
    return business


async def verify_business_manage_access(
    business: Business = Depends(get_business_or_404),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> Business:
    """Verify the current user owns the business or is an assigned manager/staff."""
    role_name = current_user.role.name if current_user.role else ""
    if role_name == "super_admin" or business.owner_id == current_user.id:
        return business

    if role_name in {"branch_manager", "staff"}:
        staff_res = await db.execute(
            select(StaffProfile).where(
                StaffProfile.user_id == current_user.id,
                StaffProfile.business_id == business.id,
            )
        )
        if staff_res.scalar_one_or_none() is not None:
            return business

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have permission to manage this business",
    )


async def get_branch_or_404(
    branch_id: int = Path(..., gt=0, description="Unique branch ID"),
    db: AsyncSession = Depends(get_async_db),
) -> Branch:
    """Resolve a Branch by ID or raise 404."""
    result = await db.execute(select(Branch).where(Branch.id == branch_id))
    branch = result.scalar_one_or_none()
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Branch not found")
    return branch


async def verify_branch_staff_access(
    branch: Branch = Depends(get_branch_or_404),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> Branch:
    """Ensure the authenticated user is the business owner or staff assigned to this branch."""
    role_name = current_user.role.name if current_user.role else ""
    if role_name == "super_admin":
        return branch

    biz_res = await db.execute(select(Business).where(Business.id == branch.business_id))
    business = biz_res.scalar_one_or_none()
    if business and business.owner_id == current_user.id:
        return branch

    if role_name in {"branch_manager", "staff"}:
        stmt = (
            select(StaffBranchAssignment)
            .join(StaffProfile, StaffProfile.id == StaffBranchAssignment.staff_id)
            .where(
                StaffProfile.user_id == current_user.id,
                StaffBranchAssignment.branch_id == branch.id,
            )
        )
        res = await db.execute(stmt)
        if res.scalar_one_or_none() is not None:
            return branch

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You are not authorized to manage queues or settings for this branch",
    )


async def get_active_subscription(
    business_id: int,
    db: AsyncSession,
) -> Optional[BusinessSubscription]:
    """Fetch the latest active BusinessSubscription with its SubscriptionPlan."""
    stmt = (
        select(BusinessSubscription)
        .options(selectinload(BusinessSubscription.plan))
        .where(
            BusinessSubscription.business_id == business_id,
            BusinessSubscription.status == "active",
        )
        .order_by(BusinessSubscription.id.desc())
    )
    result = await db.execute(stmt)
    return result.scalars().first()


__all__ = [
    "PaginationParams",
    "get_active_subscription",
    "get_async_db",
    "get_branch_or_404",
    "get_business_or_404",
    "get_current_user",
    "get_current_user_optional",
    "get_sync_db",
    "oauth2_scheme",
    "require_roles",
    "verify_branch_staff_access",
    "verify_business_manage_access",
]
