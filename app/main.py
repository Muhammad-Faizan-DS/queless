"""QueueLess – Smart Waiting Management Platform FastAPI entry point."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.db.database import Base, async_engine, sync_engine
from app.db.seed import init_db_and_seed
from app.routers import analytics_ml, auth, billing, businesses, operations, queues

STATIC_DIR = Path(__file__).resolve().parent / "static"

OPENAPI_TAGS = [
    {"name": "Health", "description": "Service liveness, UI entry, and schema metadata"},
    {"name": "Auth & Users", "description": "User registration, OAuth2/JWT login, refresh tokens, and RBAC profiles"},
    {"name": "Businesses & Branches", "description": "Business onboarding, multi-branch setup, working hours, holidays, counters, and amenities"},
    {"name": "Services & Staff", "description": "Service catalog, branch service availability, staff onboarding, skills, and shifts"},
    {"name": "Queues & Tokens", "description": "Digital queue management, online/walk-in token booking, live tracking, and staff queue operations"},
    {"name": "Subscriptions & Billing", "description": "SaaS monthly plans (Free Basic, Pro, Enterprise), coupons, invoices, and payments"},
    {"name": "Analytics, Feedback & ML", "description": "Customer feedback, notifications, multi-branch analytics, and ML wait-time prediction"},
]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize 44-table database schema, seed starter records, and load ML model on startup."""
    init_db_and_seed()
    yield
    await async_engine.dispose()
    sync_engine.dispose()


def create_application() -> FastAPI:
    """Construct and configure the FastAPI application instance."""
    settings = get_settings()

    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "Smart Waiting Management Platform REST API for clinics, salons, laboratories, "
            "repair shops, and service centers. Features 44 relational ORM tables, JWT RBAC, "
            "SaaS monthly subscription tiers, async I/O endpoints, and synchronous scikit-learn "
            "wait-time prediction."
        ),
        openapi_tags=OPENAPI_TAGS,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    # Explicit CORS configuration for allowed frontend origins
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @application.exception_handler(IntegrityError)
    async def sqlalchemy_integrity_error_handler(_request: Request, exc: IntegrityError) -> JSONResponse:
        content: dict[str, object] = {"detail": "Database constraint conflict"}
        if settings.DEBUG:
            content["error"] = str(exc.orig)
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=content,
        )

    @application.get("/", include_in_schema=False)
    async def serve_dashboard_ui() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @application.get("/display/{branch_id}", include_in_schema=False)
    async def serve_lobby_display_ui(branch_id: int) -> FileResponse:  # noqa: ARG001
        return FileResponse(STATIC_DIR / "display.html")

    @application.get("/health", tags=["Health"], summary="API Health Check")
    async def health_check() -> dict[str, str]:
        return {"status": "ok", "service": "QueueLess API", "version": settings.APP_VERSION}

    @application.get(
        "/api/v1/system/schema",
        tags=["Health"],
        summary="Introspect Relational ORM Schema (44 Tables)",
    )
    async def inspect_database_schema() -> dict[str, object]:
        tables = [
            {
                "name": table.name,
                "columns": len(table.columns),
                "foreign_keys": len(table.foreign_keys),
            }
            for table in sorted(Base.metadata.tables.values(), key=lambda t: t.name)
        ]
        return {"table_count": len(tables), "tables": tables}

    application.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    application.include_router(auth.router)
    application.include_router(businesses.router)
    application.include_router(operations.router)
    application.include_router(queues.router)
    application.include_router(billing.router)
    application.include_router(analytics_ml.router)

    return application


app = create_application()
