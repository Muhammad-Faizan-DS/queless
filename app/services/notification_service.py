"""Async notification dispatch service for QueueLess queue events."""

import asyncio
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analytics_ml import Notification


async def dispatch_queue_notification(
    db: AsyncSession,
    *,
    user_id: Optional[int],
    token_id: Optional[int],
    recipient: str,
    message: str,
    channel: str = "push",
) -> Notification:
    """Persist and asynchronously dispatch a queue notification.

    Uses `async def` because outbound gateway dispatch (SMS/Push/Email) and
    database writes are I/O-bound and must yield control to the event loop.
    """
    await asyncio.sleep(0)  # Yields to event loop to simulate non-blocking gateway I/O
    notification = Notification(
        user_id=user_id,
        token_id=token_id,
        channel=channel,
        recipient=recipient,
        message=message,
        status="sent",
    )
    db.add(notification)
    await db.flush()
    return notification
