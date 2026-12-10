"""Exports all 44 QueueLess ORM models so SQLAlchemy Base.metadata registers every table."""

from app.models.analytics_ml import (
    AuditLog,
    CustomerFeedback,
    DailyBranchMetric,
    MLModelRegistry,
    Notification,
    NotificationTemplate,
    ServicePerformanceMetric,
    WaitTimePrediction,
)
from app.models.billing import (
    BusinessSubscription,
    PaymentMethod,
    PaymentTransaction,
    PlanFeature,
    PromoCoupon,
    SubscriptionInvoice,
    SubscriptionPlan,
)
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
from app.models.identity import (
    PasswordResetToken,
    Permission,
    Role,
    RolePermission,
    User,
    UserSession,
)
from app.models.operations import (
    BranchService,
    Service,
    ServiceCategory,
    StaffBranchAssignment,
    StaffProfile,
    StaffServiceSkill,
    StaffShift,
)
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

__all__ = [
    # Identity (6)
    "Role",
    "Permission",
    "RolePermission",
    "User",
    "UserSession",
    "PasswordResetToken",
    # Billing (7)
    "SubscriptionPlan",
    "PlanFeature",
    "PromoCoupon",
    "BusinessSubscription",
    "PaymentMethod",
    "SubscriptionInvoice",
    "PaymentTransaction",
    # Business & Branches (8)
    "BusinessCategory",
    "Business",
    "BusinessSetting",
    "Branch",
    "BranchWorkingHour",
    "BranchHoliday",
    "BranchCounter",
    "BranchAmenity",
    # Services & Staff (7)
    "ServiceCategory",
    "Service",
    "BranchService",
    "StaffProfile",
    "StaffBranchAssignment",
    "StaffServiceSkill",
    "StaffShift",
    # Queues & Tokens (8)
    "CustomerProfile",
    "Queue",
    "QueueToken",
    "TokenStatusHistory",
    "TokenCheckIn",
    "QueuePauseLog",
    "WalkInRegistration",
    "AppointmentTransfer",
    # Notifications, Analytics & ML (8)
    "NotificationTemplate",
    "Notification",
    "CustomerFeedback",
    "DailyBranchMetric",
    "ServicePerformanceMetric",
    "AuditLog",
    "MLModelRegistry",
    "WaitTimePrediction",
]
