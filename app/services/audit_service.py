"""Async security and operational audit logging helper."""

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analytics_ml import AuditLog


async def record_audit_log(
    db: AsyncSession,
    *,
    actor_user_id: Optional[int],
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    details: Optional[str] = None,
) -> AuditLog:
    """Write an immutable audit log entry asynchronously."""
    log = AuditLog(
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=details,
    )
    db.add(log)
    await db.flush()
    return log
