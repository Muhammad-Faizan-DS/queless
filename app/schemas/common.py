"""Shared Pydantic response wrappers and pagination contracts."""

from typing import Generic, List, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class MessageResponse(BaseModel):
    """Standard acknowledgement payload."""

    message: str = Field(..., min_length=1, examples=["Operation completed successfully"])


class PaginatedResponse(BaseModel, Generic[T]):
    """Generic paginated list response wrapper."""

    total: int = Field(..., ge=0, description="Total matching records")
    skip: int = Field(..., ge=0, description="Number of skipped records")
    limit: int = Field(..., ge=1, le=200, description="Page size limit")
    items: List[T]
