"""Authentication, registration, JWT issuance, and session management router."""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.dependencies import get_async_db, get_current_user
from app.models.identity import Role, User, UserSession
from app.models.queue import CustomerProfile
from app.schemas.auth import (
    RefreshTokenRequest,
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from app.schemas.common import MessageResponse
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/api/v1/auth", tags=["Auth & Users"])


async def _issue_tokens_for_user(
    db: AsyncSession,
    user: User,
    request: Request,
) -> TokenResponse:
    """Create JWT access & refresh tokens and persist a UserSession row."""
    settings = get_settings()
    jti = str(uuid.uuid4())
    role_name = user.role.name if user.role else "customer"
    access_token = create_access_token(
        subject=str(user.id),
        extra_claims={"role": role_name, "email": user.email},
    )
    refresh_token = create_refresh_token(subject=str(user.id), jti=jti)

    session_row = UserSession(
        user_id=user.id,
        refresh_token_jti=jti,
        user_agent=request.headers.get("user-agent"),
        ip_address=request.client.host if request.client else None,
        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    user.last_login_at = datetime.now(timezone.utc)
    db.add(session_row)
    await db.commit()
    await db.refresh(user)

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new QueueLess user account",
    description="Creates a user with the selected role (`customer`, `business_owner`, `branch_manager`, or `staff`). Customers also get a CustomerProfile automatically.",
)
async def register_user(
    payload: UserRegisterRequest,
    db: AsyncSession = Depends(get_async_db),
) -> UserResponse:
    existing = await db.execute(select(User).where(User.email == payload.email.lower()))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    role_res = await db.execute(select(Role).where(Role.name == payload.role_name))
    role = role_res.scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Requested role does not exist")

    user = User(
        email=payload.email.lower(),
        full_name=payload.full_name,
        phone=payload.phone,
        hashed_password=hash_password(payload.password),
        role_id=role.id,
        is_active=True,
        is_verified=True,
    )
    db.add(user)
    await db.flush()

    if payload.role_name == "customer":
        db.add(CustomerProfile(user_id=user.id))

    await record_audit_log(
        db,
        actor_user_id=user.id,
        action="user_registered",
        resource_type="user",
        resource_id=str(user.id),
        details=f"Registered as {payload.role_name}",
    )
    await db.commit()

    res = await db.execute(select(User).options(selectinload(User.role)).where(User.id == user.id))
    created_user = res.scalar_one()
    return UserResponse.model_validate(created_user)


@router.post(
    "/token",
    response_model=TokenResponse,
    summary="OAuth2 Password Flow Login (Swagger Authorize compatible)",
    description="Authenticates a user with form-encoded `username` (email) and `password` and returns JWT tokens.",
)
async def login_oauth2_form(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    res = await db.execute(
        select(User).options(selectinload(User.role)).where(User.email == form_data.username.lower())
    )
    user = res.scalar_one_or_none()
    if user is None or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is inactive")

    return await _issue_tokens_for_user(db, user, request)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="JSON Login",
    description="Authenticates a user via JSON email/password payload and returns JWT access and refresh tokens.",
)
async def login_json(
    payload: UserLoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    res = await db.execute(
        select(User).options(selectinload(User.role)).where(User.email == payload.email.lower())
    )
    user = res.scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is inactive")

    return await _issue_tokens_for_user(db, user, request)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh JWT Access Token",
)
async def refresh_access_token(
    payload: RefreshTokenRequest,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    try:
        decoded = decode_token(payload.refresh_token)
        if decoded.get("type") != "refresh":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")
        user_id = int(decoded["sub"])
        token_jti = decoded.get("jti")
    except (JWTError, ValueError, KeyError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")

    if not token_jti:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token session")

    sess_res = await db.execute(
        select(UserSession).where(
            UserSession.refresh_token_jti == token_jti,
            UserSession.user_id == user_id,
        )
    )
    session_row = sess_res.scalar_one_or_none()
    if session_row is None or session_row.is_revoked:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh session has been revoked")

    now = datetime.now(timezone.utc)
    expires_at = session_row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh session has expired")

    res = await db.execute(select(User).options(selectinload(User.role)).where(User.id == user_id))
    user = res.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")

    # Rotate refresh token by revoking the consumed session
    session_row.is_revoked = True
    return await _issue_tokens_for_user(db, user, request)


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get Current Authenticated User",
)
async def read_current_user(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Revoke Active Sessions for Current User",
)
async def logout_user(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> MessageResponse:
    res = await db.execute(
        select(UserSession).where(UserSession.user_id == current_user.id, UserSession.is_revoked.is_(False))
    )
    for sess in res.scalars().all():
        sess.is_revoked = True
    await db.commit()
    return MessageResponse(message="All active sessions revoked")
