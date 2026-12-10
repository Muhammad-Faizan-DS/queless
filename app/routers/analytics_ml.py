"""Customer feedback, notifications, premium analytics, and ML wait-time prediction router."""

from datetime import date
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.dependencies import (
    get_active_subscription,
    get_async_db,
    get_branch_or_404,
    get_current_user,
    get_sync_db,
    require_roles,
    verify_business_manage_access,
)
from app.ml.wait_time_model import predict_wait_time, train_wait_time_model
from app.models.analytics_ml import (
    CustomerFeedback,
    DailyBranchMetric,
    MLModelRegistry,
    Notification,
    WaitTimePrediction,
)
from app.models.business import Branch, Business
from app.models.identity import User
from app.models.queue import Queue, QueueToken
from app.schemas.analytics_ml import (
    BranchAnalyticsSummary,
    FeedbackCreate,
    FeedbackResponse,
    MLModelInfoResponse,
    MultiBranchAnalyticsResponse,
    NotificationResponse,
    WaitTimePredictRequest,
    WaitTimePredictResponse,
)

router = APIRouter(prefix="/api/v1", tags=["Analytics, Feedback & ML"])


@router.post(
    "/tokens/{token_id}/feedback",
    response_model=FeedbackResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit Post-Service Feedback for a Completed Token",
)
async def submit_feedback(
    payload: FeedbackCreate,
    token_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_async_db),
) -> FeedbackResponse:
    token_res = await db.execute(select(QueueToken).where(QueueToken.id == token_id))
    token = token_res.scalar_one_or_none()
    if token is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Queue token not found")
    if token.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Feedback can only be submitted after the token is completed",
        )

    dup = await db.execute(select(CustomerFeedback).where(CustomerFeedback.token_id == token_id))
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Feedback already submitted for this token")

    fb = CustomerFeedback(
        token_id=token_id,
        rating=payload.rating,
        wait_satisfaction=payload.wait_satisfaction,
        comment=payload.comment,
    )
    db.add(fb)
    await db.commit()
    await db.refresh(fb)
    return FeedbackResponse.model_validate(fb)


@router.get(
    "/notifications/me",
    response_model=List[NotificationResponse],
    summary="List My Queue Notifications",
)
async def list_my_notifications(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> List[NotificationResponse]:
    res = await db.execute(
        select(Notification)
        .where(Notification.user_id == current_user.id)
        .order_by(Notification.id.desc())
        .limit(50)
    )
    return [NotificationResponse.model_validate(n) for n in res.scalars().all()]


async def _compute_branch_summary(branch: Branch, db: AsyncSession) -> BranchAnalyticsSummary:
    tokens_res = await db.execute(
        select(QueueToken)
        .join(Queue, QueueToken.queue_id == Queue.id)
        .where(Queue.branch_id == branch.id)
    )
    tokens = tokens_res.scalars().all()
    total = len(tokens)
    waiting = sum(1 for t in tokens if t.status in {"waiting", "called"})
    serving = sum(1 for t in tokens if t.status == "serving")
    completed = sum(1 for t in tokens if t.status == "completed")
    no_show = sum(1 for t in tokens if t.status == "no_show")
    cancelled = sum(1 for t in tokens if t.status == "cancelled")
    avg_wait = round(sum(t.estimated_wait_mins for t in tokens) / total, 2) if total else 0.0

    avg_rating_val = (
        await db.execute(
            select(func.avg(CustomerFeedback.rating))
            .join(QueueToken, CustomerFeedback.token_id == QueueToken.id)
            .join(Queue, QueueToken.queue_id == Queue.id)
            .where(Queue.branch_id == branch.id)
        )
    ).scalar_one()

    return BranchAnalyticsSummary(
        branch_id=branch.id,
        branch_name=branch.name,
        total_tokens=total,
        waiting_tokens=waiting,
        serving_tokens=serving,
        completed_tokens=completed,
        no_show_tokens=no_show,
        cancelled_tokens=cancelled,
        avg_estimated_wait_mins=avg_wait,
        avg_rating=round(float(avg_rating_val), 2) if avg_rating_val is not None else None,
    )


@router.get(
    "/analytics/branches/{branch_id}/summary",
    response_model=BranchAnalyticsSummary,
    summary="Single-Branch Operational Analytics Summary",
)
async def get_branch_analytics(
    branch: Branch = Depends(get_branch_or_404),
    _user: User = Depends(require_roles("business_owner", "branch_manager", "staff")),
    db: AsyncSession = Depends(get_async_db),
) -> BranchAnalyticsSummary:
    return await _compute_branch_summary(branch, db)


@router.get(
    "/analytics/branches/{branch_id}/daily-metrics",
    summary="7-Day Daily Branch Metrics for Charts",
)
async def get_branch_daily_metrics(
    branch: Branch = Depends(get_branch_or_404),
    db: AsyncSession = Depends(get_async_db),
) -> list[dict[str, object]]:
    res = await db.execute(
        select(DailyBranchMetric)
        .where(DailyBranchMetric.branch_id == branch.id)
        .order_by(DailyBranchMetric.metric_date.asc())
        .limit(14)
    )
    return [
        {
            "metric_date": m.metric_date.isoformat(),
            "total_tokens": m.total_tokens,
            "completed_tokens": m.completed_tokens,
            "no_show_tokens": m.no_show_tokens,
            "cancelled_tokens": m.cancelled_tokens,
            "avg_wait_mins": m.avg_wait_mins,
            "avg_rating": m.avg_rating,
        }
        for m in res.scalars().all()
    ]


@router.get(
    "/analytics/businesses/{business_id}/multi-branch",
    response_model=MultiBranchAnalyticsResponse,
    summary="Premium Multi-Branch Analytics Dashboard (Paid Plan Feature)",
    description="Aggregates waiting time, throughput, and customer satisfaction across all branches. Requires an active paid plan with `analytics_enabled=True`.",
)
async def get_multi_branch_analytics(
    business: Business = Depends(verify_business_manage_access),
    db: AsyncSession = Depends(get_async_db),
) -> MultiBranchAnalyticsResponse:
    sub = await get_active_subscription(business.id, db)
    if sub is None or not sub.plan.analytics_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Premium Multi-Branch Analytics requires a Pro Monthly or Enterprise Multi-Branch subscription.",
        )

    branches_res = await db.execute(select(Branch).where(Branch.business_id == business.id).order_by(Branch.id))
    branches = branches_res.scalars().all()
    summaries = [await _compute_branch_summary(b, db) for b in branches]

    total_tokens = sum(s.total_tokens for s in summaries)
    overall_avg_wait = (
        round(sum(s.avg_estimated_wait_mins * s.total_tokens for s in summaries) / total_tokens, 2)
        if total_tokens
        else 0.0
    )

    return MultiBranchAnalyticsResponse(
        business_id=business.id,
        business_name=business.name,
        as_of_date=date.today(),
        total_branches=len(summaries),
        total_tokens_across_branches=total_tokens,
        overall_avg_wait_mins=overall_avg_wait,
        branches=summaries,
    )


@router.post(
    "/ml/predict-wait-time",
    response_model=WaitTimePredictResponse,
    summary="Predict Queue Waiting Time (ML Model Inference)",
    description="Synchronous CPU-bound endpoint running a trained scikit-learn RandomForestRegressor to predict expected wait time in minutes and confidence bounds.",
)
def predict_queue_wait_time(
    payload: WaitTimePredictRequest,
    db: Session = Depends(get_sync_db),
) -> WaitTimePredictResponse:
    # Synchronous `def` route: CPU-bound scikit-learn inference executes in FastAPI's threadpool
    active_model = (
        db.query(MLModelRegistry)
        .filter(MLModelRegistry.is_active.is_(True))
        .order_by(MLModelRegistry.id.desc())
        .first()
    )

    result = predict_wait_time(
        queue_length_ahead=payload.queue_length_ahead,
        active_counters=payload.active_counters,
        avg_service_duration_mins=payload.avg_service_duration_mins,
        hour_of_day=payload.hour_of_day,
        day_of_week=payload.day_of_week,
        is_holiday_eve=payload.is_holiday_eve,
        artifact_path=active_model.artifact_path if active_model else None,
    )

    log_id = None
    if active_model is not None:
        if payload.token_id is not None:
            token_exists = db.query(QueueToken.id).filter(QueueToken.id == payload.token_id).first()
            if token_exists is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced token_id not found")

        pred_log = WaitTimePrediction(
            model_id=active_model.id,
            token_id=payload.token_id,
            queue_length_ahead=payload.queue_length_ahead,
            active_counters=payload.active_counters,
            avg_service_duration_mins=payload.avg_service_duration_mins,
            hour_of_day=payload.hour_of_day,
            day_of_week=payload.day_of_week,
            is_holiday_eve=payload.is_holiday_eve,
            predicted_wait_mins=float(result["predicted_wait_mins"]),
        )
        db.add(pred_log)
        db.commit()
        db.refresh(pred_log)
        log_id = pred_log.id

    return WaitTimePredictResponse(
        predicted_wait_mins=float(result["predicted_wait_mins"]),
        confidence_interval_mins=list(result["confidence_interval_mins"]),
        model_version=str(result["model_version"]),
        algorithm=str(result["algorithm"]),
        prediction_log_id=log_id,
    )


@router.get(
    "/ml/model",
    response_model=MLModelInfoResponse,
    summary="Get Active ML Wait-Time Model Metadata",
)
def get_active_ml_model_info(db: Session = Depends(get_sync_db)) -> MLModelInfoResponse:
    model = (
        db.query(MLModelRegistry)
        .filter(MLModelRegistry.is_active.is_(True))
        .order_by(MLModelRegistry.id.desc())
        .first()
    )
    if model is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active ML model registered")
    return MLModelInfoResponse.model_validate(model)


@router.post(
    "/ml/retrain",
    response_model=MLModelInfoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Retrain & Register ML Wait-Time Model (Admin Only)",
)
def retrain_ml_model(
    version: str = Query(default="v1.1.0", pattern=r"^v[0-9]+\.[0-9]+\.[0-9]+$"),
    _admin: User = Depends(require_roles("super_admin")),
    db: Session = Depends(get_sync_db),
) -> MLModelInfoResponse:
    existing = db.query(MLModelRegistry).filter(MLModelRegistry.version == version).first()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Model version {version} already exists")

    # Gather real historical wait-time observations from completed tokens if available
    import numpy as np

    completed_rows = (
        db.query(QueueToken)
        .filter(
            QueueToken.status == "completed",
            QueueToken.called_at.isnot(None),
            QueueToken.created_at.isnot(None),
        )
        .limit(5000)
        .all()
    )
    historical_samples = None
    if completed_rows:
        X_list = []
        y_list = []
        for tok in completed_rows:
            actual_wait = max(0.0, (tok.called_at - tok.created_at).total_seconds() / 60.0)
            if actual_wait > 360:
                continue
            avg_dur = float(tok.queue.service.avg_duration_mins) if tok.queue and tok.queue.service else 15.0
            X_list.append(
                [
                    float(max(tok.token_number - 1, 0)),
                    2.0,
                    avg_dur,
                    float(tok.created_at.hour),
                    float(tok.created_at.weekday()),
                    0.0,
                ]
            )
            y_list.append(actual_wait)
        if X_list:
            historical_samples = (np.array(X_list, dtype=float), np.array(y_list, dtype=float))

    metrics = train_wait_time_model(version=version, historical_samples=historical_samples)
    for m in db.query(MLModelRegistry).filter(MLModelRegistry.is_active.is_(True)).all():
        m.is_active = False

    new_model = MLModelRegistry(
        model_name=str(metrics["model_name"]),
        version=str(metrics["version"]),
        algorithm=str(metrics["algorithm"]),
        mae_minutes=float(metrics["mae_minutes"]),
        r2_score=float(metrics["r2_score"]),
        training_samples=int(metrics["training_samples"]),
        artifact_path=str(metrics["artifact_path"]),
        is_active=True,
    )
    db.add(new_model)
    db.commit()
    db.refresh(new_model)
    return MLModelInfoResponse.model_validate(new_model)
