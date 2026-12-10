"""Digital queues, customer token booking/tracking, and staff queue management router."""

import asyncio
from datetime import date, datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.dependencies import (
    PaginationParams,
    get_async_db,
    get_current_user,
    get_current_user_optional,
    verify_branch_staff_access,
)
from app.ml.wait_time_model import predict_wait_time
from app.models.business import Branch, BranchCounter
from app.models.identity import User
from app.models.operations import BranchService, Service, StaffProfile
from app.models.queue import (
    AppointmentTransfer,
    CustomerProfile,
    Queue,
    QueuePauseLog,
    QueueToken,
    TokenCheckIn,
    TokenStatusHistory,
    WalkInRegistration,
)
from app.schemas.common import PaginatedResponse
from app.schemas.queue import (
    CheckInRequest,
    CheckInResponse,
    QueueCreate,
    QueueResponse,
    QueueStatusUpdate,
    TokenBookRequest,
    TokenCallRequest,
    TokenResponse,
    TokenStatusHistoryResponse,
    TokenTrackingResponse,
    TokenTransferRequest,
    WalkInTokenRequest,
)
from app.services.notification_service import dispatch_queue_notification
from app.services.realtime_service import queue_event_bus

router = APIRouter(prefix="/api/v1/queues", tags=["Queues & Tokens"])


async def _get_queue_or_404(queue_id: int, db: AsyncSession) -> Queue:
    res = await db.execute(
        select(Queue).options(selectinload(Queue.service), selectinload(Queue.branch)).where(Queue.id == queue_id)
    )
    queue = res.scalar_one_or_none()
    if queue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Queue not found")
    return queue


async def _get_token_or_404(token_id: int, db: AsyncSession) -> QueueToken:
    res = await db.execute(
        select(QueueToken)
        .options(selectinload(QueueToken.queue).selectinload(Queue.service), selectinload(QueueToken.counter))
        .where(QueueToken.id == token_id)
    )
    token = res.scalar_one_or_none()
    if token is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Queue token not found")
    return token


async def _count_active_counters(branch_id: int, db: AsyncSession) -> int:
    count = (
        await db.execute(
            select(func.count(BranchCounter.id)).where(
                BranchCounter.branch_id == branch_id,
                BranchCounter.is_active.is_(True),
            )
        )
    ).scalar_one()
    return max(int(count), 1)


async def _estimate_wait_async(queue: Queue, tokens_ahead: int, db: AsyncSession) -> tuple[int, float]:
    """Compute rule-based + ML-predicted wait time without blocking the event loop."""
    avg_dur = float(queue.service.avg_duration_mins if queue.service else 15)
    active_counters = await _count_active_counters(queue.branch_id, db)
    now = datetime.now(timezone.utc)

    # Offload CPU-bound scikit-learn inference to worker threadpool
    ml_result = await asyncio.to_thread(
        predict_wait_time,
        queue_length_ahead=tokens_ahead,
        active_counters=active_counters,
        avg_service_duration_mins=avg_dur,
        hour_of_day=now.hour,
        day_of_week=now.weekday(),
        is_holiday_eve=False,
    )
    ml_mins = float(ml_result["predicted_wait_mins"])
    return max(0, round(ml_mins)), ml_mins


@router.post(
    "",
    response_model=QueueResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create / Open a Digital Queue",
    description="Creates a daily digital queue for a branch and service (staff/owner only).",
)
async def create_queue(
    payload: QueueCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> QueueResponse:
    branch_res = await db.execute(select(Branch).where(Branch.id == payload.branch_id))
    branch = branch_res.scalar_one_or_none()
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Branch not found")
    await verify_branch_staff_access(branch=branch, current_user=current_user, db=db)

    svc_res = await db.execute(
        select(BranchService).where(
            BranchService.branch_id == payload.branch_id,
            BranchService.service_id == payload.service_id,
            BranchService.is_available.is_(True),
        )
    )
    if svc_res.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Service is not enabled at this branch",
        )

    dup = await db.execute(
        select(Queue).where(
            Queue.branch_id == payload.branch_id,
            Queue.service_id == payload.service_id,
            Queue.queue_date == payload.queue_date,
        )
    )
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A queue already exists for this branch, service, and date",
        )

    queue = Queue(
        branch_id=payload.branch_id,
        service_id=payload.service_id,
        queue_date=payload.queue_date,
        prefix=payload.prefix,
        max_capacity=payload.max_capacity,
        status="open",
    )
    db.add(queue)
    await db.commit()
    await db.refresh(queue)
    queue_event_bus.publish("queue_updated", branch_id=queue.branch_id, queue_id=queue.id, payload={"status": queue.status})
    return QueueResponse.model_validate(queue)


@router.get(
    "",
    response_model=PaginatedResponse[QueueResponse],
    summary="List Digital Queues",
)
async def list_queues(
    branch_id: Optional[int] = Query(default=None, gt=0, description="Filter by branch ID"),
    service_id: Optional[int] = Query(default=None, gt=0, description="Filter by service ID"),
    queue_date: Optional[date] = Query(default=None, description="Filter by date"),
    status_filter: Optional[str] = Query(default=None, alias="status", description="Filter by open/paused/closed"),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_async_db),
) -> PaginatedResponse[QueueResponse]:
    stmt = select(Queue)
    count_stmt = select(func.count(Queue.id))
    if branch_id is not None:
        stmt = stmt.where(Queue.branch_id == branch_id)
        count_stmt = count_stmt.where(Queue.branch_id == branch_id)
    if service_id is not None:
        stmt = stmt.where(Queue.service_id == service_id)
        count_stmt = count_stmt.where(Queue.service_id == service_id)
    if queue_date is not None:
        stmt = stmt.where(Queue.queue_date == queue_date)
        count_stmt = count_stmt.where(Queue.queue_date == queue_date)
    if status_filter is not None:
        stmt = stmt.where(Queue.status == status_filter)
        count_stmt = count_stmt.where(Queue.status == status_filter)

    total = (await db.execute(count_stmt)).scalar_one()
    res = await db.execute(stmt.order_by(Queue.id.desc()).offset(pagination.skip).limit(pagination.limit))
    items = [QueueResponse.model_validate(q) for q in res.scalars().all()]
    return PaginatedResponse(total=total, skip=pagination.skip, limit=pagination.limit, items=items)


@router.patch(
    "/{queue_id}/status",
    response_model=QueueResponse,
    summary="Open, Pause, or Close a Queue (Staff Dashboard)",
)
async def update_queue_status(
    payload: QueueStatusUpdate,
    queue_id: int = Path(..., gt=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> QueueResponse:
    queue = await _get_queue_or_404(queue_id, db)
    await verify_branch_staff_access(branch=queue.branch, current_user=current_user, db=db)

    old_status = queue.status
    queue.status = payload.status

    if payload.status == "paused" and old_status != "paused":
        db.add(
            QueuePauseLog(
                queue_id=queue.id,
                paused_by_user_id=current_user.id,
                reason=payload.reason or "Paused by staff",
            )
        )
    elif payload.status == "open" and old_status == "paused":
        open_log_res = await db.execute(
            select(QueuePauseLog)
            .where(QueuePauseLog.queue_id == queue.id, QueuePauseLog.resumed_at.is_(None))
            .order_by(QueuePauseLog.id.desc())
        )
        open_log = open_log_res.scalars().first()
        if open_log:
            open_log.resumed_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(queue)
    queue_event_bus.publish("queue_updated", branch_id=queue.branch_id, queue_id=queue.id, payload={"status": queue.status})
    return QueueResponse.model_validate(queue)


@router.post(
    "/tokens/book",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Book a Digital Queue Token Online",
    description="Generates a sequential queue number, computes ML-estimated waiting time, records status history, and dispatches an async confirmation notification.",
)
async def book_queue_token(
    payload: TokenBookRequest,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    queue = await _get_queue_or_404(payload.queue_id, db)
    if queue.status != "open":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot book token: queue is currently '{queue.status}'",
        )
    if queue.last_issued_number >= queue.max_capacity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Queue has reached its maximum daily capacity",
        )

    waiting_ahead = (
        await db.execute(
            select(func.count(QueueToken.id)).where(
                QueueToken.queue_id == queue.id,
                QueueToken.status.in_(["waiting", "called"]),
            )
        )
    ).scalar_one()

    est_mins, _ = await _estimate_wait_async(queue, int(waiting_ahead), db)

    queue.last_issued_number += 1
    token_num = queue.last_issued_number
    token_code = f"{queue.prefix}-{token_num:03d}"

    customer_profile_id = None
    if current_user is not None:
        cp_res = await db.execute(select(CustomerProfile).where(CustomerProfile.user_id == current_user.id))
        cp = cp_res.scalar_one_or_none()
        if cp is None:
            cp = CustomerProfile(user_id=current_user.id)
            db.add(cp)
            await db.flush()
        customer_profile_id = cp.id

    token = QueueToken(
        queue_id=queue.id,
        customer_id=customer_profile_id,
        token_number=token_num,
        token_code=token_code,
        customer_name=payload.customer_name,
        customer_phone=payload.customer_phone,
        booking_channel="online",
        priority=payload.priority,
        status="waiting",
        estimated_wait_mins=est_mins,
        notes=payload.notes,
    )
    db.add(token)
    await db.flush()

    db.add(
        TokenStatusHistory(
            token_id=token.id,
            changed_by_user_id=current_user.id if current_user else None,
            from_status=None,
            to_status="waiting",
            reason="Token booked online",
        )
    )

    recipient = (
        current_user.email if current_user else (payload.customer_phone or payload.customer_name)
    )
    await dispatch_queue_notification(
        db,
        user_id=current_user.id if current_user else None,
        token_id=token.id,
        recipient=recipient,
        message=f"Token {token_code} confirmed. Estimated wait: {est_mins} mins.",
    )
    await db.commit()
    await db.refresh(token)
    queue_event_bus.publish(
        "token_created",
        branch_id=queue.branch_id,
        queue_id=queue.id,
        token_id=token.id,
        payload={"token_code": token.token_code, "status": token.status},
    )
    return TokenResponse.model_validate(token)


@router.post(
    "/tokens/walk-in",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Issue a Walk-In Kiosk/Reception Token (Staff)",
)
async def issue_walk_in_token(
    payload: WalkInTokenRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    queue = await _get_queue_or_404(payload.queue_id, db)
    await verify_branch_staff_access(branch=queue.branch, current_user=current_user, db=db)

    if queue.status != "open":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Queue is '{queue.status}'")
    if queue.last_issued_number >= queue.max_capacity:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Queue capacity reached")

    waiting_ahead = (
        await db.execute(
            select(func.count(QueueToken.id)).where(
                QueueToken.queue_id == queue.id,
                QueueToken.status.in_(["waiting", "called"]),
            )
        )
    ).scalar_one()
    est_mins, _ = await _estimate_wait_async(queue, int(waiting_ahead), db)

    queue.last_issued_number += 1
    token_num = queue.last_issued_number
    token_code = f"{queue.prefix}-{token_num:03d}"

    staff_res = await db.execute(select(StaffProfile).where(StaffProfile.user_id == current_user.id))
    staff = staff_res.scalar_one_or_none()

    token = QueueToken(
        queue_id=queue.id,
        token_number=token_num,
        token_code=token_code,
        customer_name=payload.customer_name,
        customer_phone=payload.customer_phone,
        booking_channel="walk_in",
        priority=3 if payload.is_senior_or_urgent else 1,
        status="waiting",
        estimated_wait_mins=est_mins,
    )
    db.add(token)
    await db.flush()

    db.add(
        WalkInRegistration(
            token_id=token.id,
            registered_by_staff_id=staff.id if staff else None,
            kiosk_identifier=payload.kiosk_identifier,
            is_senior_or_urgent=payload.is_senior_or_urgent,
        )
    )
    db.add(
        TokenStatusHistory(
            token_id=token.id,
            changed_by_user_id=current_user.id,
            from_status=None,
            to_status="waiting",
            reason="Walk-in token issued",
        )
    )
    await db.commit()
    await db.refresh(token)
    queue_event_bus.publish(
        "token_created",
        branch_id=queue.branch_id,
        queue_id=queue.id,
        token_id=token.id,
        payload={"token_code": token.token_code, "status": token.status},
    )
    return TokenResponse.model_validate(token)


@router.get(
    "/tokens/{token_id}/track",
    response_model=TokenTrackingResponse,
    summary="Track Customer Live Queue Position & Dynamic Wait Time",
    description="Shows live tokens ahead, currently serving number, ML-updated wait estimate, and status transition timeline.",
)
async def track_token(
    token_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_async_db),
) -> TokenTrackingResponse:
    token = await _get_token_or_404(token_id, db)
    queue = token.queue

    tokens_ahead = 0
    if token.status == "waiting":
        tokens_ahead = int(
            (
                await db.execute(
                    select(func.count(QueueToken.id)).where(
                        QueueToken.queue_id == queue.id,
                        QueueToken.status.in_(["waiting", "called"]),
                        QueueToken.token_number < token.token_number,
                    )
                )
            ).scalar_one()
        )

    est_mins, ml_mins = await _estimate_wait_async(queue, tokens_ahead, db)

    hist_res = await db.execute(
        select(TokenStatusHistory)
        .where(TokenStatusHistory.token_id == token.id)
        .order_by(TokenStatusHistory.id)
    )
    history = [TokenStatusHistoryResponse.model_validate(h) for h in hist_res.scalars().all()]

    return TokenTrackingResponse(
        token_id=token.id,
        token_code=token.token_code,
        queue_id=queue.id,
        queue_status=queue.status,
        token_status=token.status,
        current_serving_number=queue.current_serving_number,
        tokens_ahead=tokens_ahead,
        estimated_wait_mins=est_mins,
        ml_predicted_wait_mins=ml_mins,
        counter_name=token.counter.name if token.counter else None,
        history=history,
    )


@router.get(
    "/{queue_id}/tokens",
    response_model=PaginatedResponse[TokenResponse],
    summary="List Tokens in a Queue (Staff Dashboard)",
)
async def list_queue_tokens(
    queue_id: int = Path(..., gt=0),
    status_filter: Optional[str] = Query(default=None, alias="status", description="Filter by token status"),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_async_db),
) -> PaginatedResponse[TokenResponse]:
    await _get_queue_or_404(queue_id, db)
    stmt = select(QueueToken).where(QueueToken.queue_id == queue_id)
    count_stmt = select(func.count(QueueToken.id)).where(QueueToken.queue_id == queue_id)
    if status_filter:
        stmt = stmt.where(QueueToken.status == status_filter)
        count_stmt = count_stmt.where(QueueToken.status == status_filter)

    total = (await db.execute(count_stmt)).scalar_one()
    res = await db.execute(
        stmt.order_by(QueueToken.priority.desc(), QueueToken.token_number.asc())
        .offset(pagination.skip)
        .limit(pagination.limit)
    )
    items = [TokenResponse.model_validate(t) for t in res.scalars().all()]
    return PaginatedResponse(total=total, skip=pagination.skip, limit=pagination.limit, items=items)


@router.post(
    "/tokens/{token_id}/check-in",
    response_model=CheckInResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Confirm Customer Arrival Check-In",
)
async def check_in_token(
    payload: CheckInRequest,
    token_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_async_db),
) -> CheckInResponse:
    token = await _get_token_or_404(token_id, db)
    if token.status in {"completed", "cancelled", "no_show"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot check in token in '{token.status}' status")

    existing = await db.execute(select(TokenCheckIn).where(TokenCheckIn.token_id == token.id))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Token already checked in")

    checkin = TokenCheckIn(token_id=token.id, check_in_method=payload.check_in_method)
    db.add(checkin)
    await db.commit()
    await db.refresh(checkin)
    queue_event_bus.publish(
        "token_updated",
        branch_id=token.queue.branch_id,
        queue_id=token.queue_id,
        token_id=token.id,
        payload={"token_code": token.token_code, "event": "checked_in"},
    )
    return CheckInResponse.model_validate(checkin)


@router.post(
    "/{queue_id}/call-next",
    response_model=TokenResponse,
    summary="Call Next Waiting Token (Staff Dashboard)",
    description="Selects the highest-priority next waiting token, transitions it to `called`, assigns the counter/staff, updates the queue display number, and notifies the customer.",
)
async def call_next_token(
    payload: TokenCallRequest,
    queue_id: int = Path(..., gt=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    queue = await _get_queue_or_404(queue_id, db)
    await verify_branch_staff_access(branch=queue.branch, current_user=current_user, db=db)

    if queue.status != "open":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Queue is '{queue.status}'")

    next_res = await db.execute(
        select(QueueToken)
        .where(QueueToken.queue_id == queue.id, QueueToken.status == "waiting")
        .order_by(QueueToken.priority.desc(), QueueToken.token_number.asc())
        .limit(1)
    )
    token = next_res.scalar_one_or_none()
    if token is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No waiting tokens left in queue")

    staff_res = await db.execute(select(StaffProfile).where(StaffProfile.user_id == current_user.id))
    staff = staff_res.scalar_one_or_none()

    token.status = "called"
    token.called_at = datetime.now(timezone.utc)
    token.counter_id = payload.counter_id
    if staff:
        token.assigned_staff_id = staff.id

    queue.current_serving_number = token.token_number

    db.add(
        TokenStatusHistory(
            token_id=token.id,
            changed_by_user_id=current_user.id,
            from_status="waiting",
            to_status="called",
            reason=payload.notes or "Called by staff",
        )
    )

    await dispatch_queue_notification(
        db,
        user_id=None,
        token_id=token.id,
        recipient=token.customer_phone or token.customer_name,
        message=f"Token {token.token_code} is now called! Please proceed to counter.",
    )
    await db.commit()
    await db.refresh(token)
    queue_event_bus.publish(
        "token_updated",
        branch_id=queue.branch_id,
        queue_id=queue.id,
        token_id=token.id,
        payload={"token_code": token.token_code, "status": token.status},
    )
    return TokenResponse.model_validate(token)


@router.post(
    "/tokens/{token_id}/serve",
    response_model=TokenResponse,
    summary="Start Serving a Token (Staff Dashboard)",
)
async def start_serving_token(
    token_id: int = Path(..., gt=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    token = await _get_token_or_404(token_id, db)
    branch_res = await db.execute(select(Branch).where(Branch.id == token.queue.branch_id))
    branch = branch_res.scalar_one()
    await verify_branch_staff_access(branch=branch, current_user=current_user, db=db)

    if token.status not in {"waiting", "called"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot serve token in '{token.status}' status")

    prev_status = token.status
    now = datetime.now(timezone.utc)
    token.status = "serving"
    token.serving_started_at = now
    created_utc = token.created_at.replace(tzinfo=timezone.utc) if token.created_at.tzinfo is None else token.created_at
    token.actual_wait_mins = max(0, int((now - created_utc).total_seconds() // 60))

    db.add(
        TokenStatusHistory(
            token_id=token.id,
            changed_by_user_id=current_user.id,
            from_status=prev_status,
            to_status="serving",
            reason="Service started",
        )
    )
    await db.commit()
    await db.refresh(token)
    queue_event_bus.publish(
        "token_updated",
        branch_id=branch.id,
        queue_id=token.queue_id,
        token_id=token.id,
        payload={"token_code": token.token_code, "status": token.status},
    )
    return TokenResponse.model_validate(token)


@router.post(
    "/tokens/{token_id}/complete",
    response_model=TokenResponse,
    summary="Mark Token Completed (Staff Dashboard)",
)
async def complete_token(
    token_id: int = Path(..., gt=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    token = await _get_token_or_404(token_id, db)
    branch_res = await db.execute(select(Branch).where(Branch.id == token.queue.branch_id))
    branch = branch_res.scalar_one()
    await verify_branch_staff_access(branch=branch, current_user=current_user, db=db)

    if token.status not in {"called", "serving"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot complete token in '{token.status}' status")

    prev_status = token.status
    token.status = "completed"
    token.completed_at = datetime.now(timezone.utc)

    db.add(
        TokenStatusHistory(
            token_id=token.id,
            changed_by_user_id=current_user.id,
            from_status=prev_status,
            to_status="completed",
            reason="Service completed",
        )
    )
    await db.commit()
    await db.refresh(token)
    queue_event_bus.publish(
        "token_updated",
        branch_id=branch.id,
        queue_id=token.queue_id,
        token_id=token.id,
        payload={"token_code": token.token_code, "status": token.status},
    )
    return TokenResponse.model_validate(token)


@router.post(
    "/tokens/{token_id}/no-show",
    response_model=TokenResponse,
    summary="Mark Token as No-Show (Staff Dashboard)",
)
async def mark_token_no_show(
    token_id: int = Path(..., gt=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    token = await _get_token_or_404(token_id, db)
    branch_res = await db.execute(select(Branch).where(Branch.id == token.queue.branch_id))
    branch = branch_res.scalar_one()
    await verify_branch_staff_access(branch=branch, current_user=current_user, db=db)

    if token.status not in {"waiting", "called"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot mark no-show from '{token.status}'")

    prev_status = token.status
    token.status = "no_show"
    if token.customer_id:
        cp_res = await db.execute(select(CustomerProfile).where(CustomerProfile.id == token.customer_id))
        cp = cp_res.scalar_one_or_none()
        if cp:
            cp.no_show_count += 1

    db.add(
        TokenStatusHistory(
            token_id=token.id,
            changed_by_user_id=current_user.id,
            from_status=prev_status,
            to_status="no_show",
            reason="Customer did not arrive when called",
        )
    )
    await db.commit()
    await db.refresh(token)
    queue_event_bus.publish(
        "token_updated",
        branch_id=branch.id,
        queue_id=token.queue_id,
        token_id=token.id,
        payload={"token_code": token.token_code, "status": token.status},
    )
    return TokenResponse.model_validate(token)


@router.post(
    "/tokens/{token_id}/cancel",
    response_model=TokenResponse,
    summary="Cancel a Waiting Token",
)
async def cancel_token(
    token_id: int = Path(..., gt=0),
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    token = await _get_token_or_404(token_id, db)
    if token.status not in {"waiting", "called"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Token cannot be cancelled in '{token.status}' status")

    prev_status = token.status
    token.status = "cancelled"
    db.add(
        TokenStatusHistory(
            token_id=token.id,
            changed_by_user_id=current_user.id if current_user else None,
            from_status=prev_status,
            to_status="cancelled",
            reason="Cancelled",
        )
    )
    branch_id = token.queue.branch_id
    await db.commit()
    await db.refresh(token)
    queue_event_bus.publish(
        "token_updated",
        branch_id=branch_id,
        queue_id=token.queue_id,
        token_id=token.id,
        payload={"token_code": token.token_code, "status": token.status},
    )
    return TokenResponse.model_validate(token)


@router.post(
    "/tokens/{token_id}/transfer",
    response_model=TokenResponse,
    summary="Transfer Token to Another Queue or Counter (Staff)",
)
async def transfer_token(
    payload: TokenTransferRequest,
    token_id: int = Path(..., gt=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    token = await _get_token_or_404(token_id, db)
    branch_res = await db.execute(select(Branch).where(Branch.id == token.queue.branch_id))
    branch = branch_res.scalar_one()
    await verify_branch_staff_access(branch=branch, current_user=current_user, db=db)

    target_queue = await _get_queue_or_404(payload.to_queue_id, db)
    if target_queue.status != "open":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Target queue is not open")

    old_queue_id = token.queue_id
    old_counter_id = token.counter_id

    if target_queue.id != old_queue_id:
        target_queue.last_issued_number += 1
        token.queue_id = target_queue.id
        token.token_number = target_queue.last_issued_number
        token.token_code = f"{target_queue.prefix}-{token.token_number:03d}"

    token.counter_id = payload.to_counter_id
    token.status = "waiting"

    db.add(
        AppointmentTransfer(
            token_id=token.id,
            from_queue_id=old_queue_id,
            to_queue_id=target_queue.id,
            from_counter_id=old_counter_id,
            to_counter_id=payload.to_counter_id,
            transferred_by_user_id=current_user.id,
            reason=payload.reason,
        )
    )
    await db.commit()
    await db.refresh(token)
    queue_event_bus.publish(
        "token_updated",
        branch_id=target_queue.branch_id,
        queue_id=target_queue.id,
        token_id=token.id,
        payload={"token_code": token.token_code, "status": token.status},
    )
    return TokenResponse.model_validate(token)


@router.get(
    "/stream",
    summary="Real-Time Server-Sent Events (SSE) Queue Stream",
    description="Streams live queue and token state changes as Server-Sent Events for dashboards, trackers, and lobby TV displays.",
)
async def stream_queue_events(
    branch_id: Optional[int] = Query(default=None, gt=0, description="Optional branch filter"),
    queue_id: Optional[int] = Query(default=None, gt=0, description="Optional queue filter"),
) -> StreamingResponse:
    return StreamingResponse(
        queue_event_bus.subscribe(branch_id=branch_id, queue_id=queue_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/branch/{branch_id}/display",
    summary="Public Lobby TV Display Feed for a Branch",
    description="Returns currently called/serving tokens (with counters) and upcoming waiting tokens for a public waiting-room screen.",
)
async def get_branch_lobby_display(
    branch_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_async_db),
) -> dict[str, object]:
    branch_res = await db.execute(select(Branch).where(Branch.id == branch_id))
    branch = branch_res.scalar_one_or_none()
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Branch not found")

    queues_res = await db.execute(
        select(Queue)
        .options(selectinload(Queue.service))
        .where(Queue.branch_id == branch_id)
        .order_by(Queue.id.desc())
    )
    queues = queues_res.scalars().all()
    queue_ids = [q.id for q in queues]
    service_by_q = {q.id: (q.service.name if q.service else "General") for q in queues}

    now_serving = []
    waiting = []
    if queue_ids:
        tok_res = await db.execute(
            select(QueueToken)
            .options(selectinload(QueueToken.counter))
            .where(
                QueueToken.queue_id.in_(queue_ids),
                QueueToken.status.in_(["called", "serving", "waiting"]),
            )
            .order_by(QueueToken.priority.desc(), QueueToken.token_number.asc())
        )
        for t in tok_res.scalars().all():
            item = {
                "token_id": t.id,
                "token_code": t.token_code,
                "status": t.status,
                "priority": t.priority,
                "estimated_wait_mins": t.estimated_wait_mins,
                "service_name": service_by_q.get(t.queue_id, "General"),
                "counter_name": t.counter.name if t.counter else None,
            }
            if t.status in {"called", "serving"}:
                now_serving.append(item)
            else:
                waiting.append(item)

    return {
        "branch_id": branch.id,
        "branch_name": branch.name,
        "city": branch.city,
        "open_queues": sum(1 for q in queues if q.status == "open"),
        "now_serving": now_serving,
        "waiting": waiting,
    }
