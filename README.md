# QueueLess – Smart Waiting Management Platform (FastAPI)

QueueLess is a multi-tenant, subscription-backed digital queue management REST API built with **FastAPI**, **SQLAlchemy 2.0 (async + sync)**, **Pydantic v2**, **JWT RBAC**, and **scikit-learn** wait-time prediction.

It eliminates physical waiting lines for **clinics, salons, laboratories, repair shops, and service centers** while supporting **Free Basic**, **Pro Monthly**, and **Enterprise Multi-Branch** SaaS plans.

## Project Architecture

```text
queless/
├── app/
│   ├── core/
│   │   ├── config.py          # Pydantic Settings & CORS origins
│   │   └── security.py        # Bcrypt hashing & JWT access/refresh tokens
│   ├── db/
│   │   ├── database.py        # Async (aiosqlite) + Sync SQLAlchemy engines & sessions
│   │   └── seed.py            # Auto-creates all 44 tables & starter seed data
│   ├── ml/
│   │   └── wait_time_model.py # RandomForestRegressor wait-time model (Week 13 ML Serving)
│   ├── models/                # 44 interconnected relational ORM models across 6 domains
│   │   ├── identity.py        # 6 tables: roles, permissions, users, sessions, etc.
│   │   ├── billing.py         # 7 tables: plans, features, subscriptions, invoices, payments
│   │   ├── business.py        # 8 tables: businesses, branches, hours, holidays, counters
│   │   ├── operations.py      # 7 tables: service categories, services, staff, shifts
│   │   ├── queue.py           # 8 tables: queues, tokens, status history, check-ins, walk-ins
│   │   └── analytics_ml.py    # 8 tables: notifications, feedback, metrics, audit, ML registry
│   ├── routers/               # Modular RESTful API routers
│   │   ├── auth.py
│   │   ├── businesses.py
│   │   ├── operations.py
│   │   ├── queues.py
│   │   ├── billing.py
│   │   └── analytics_ml.py
│   ├── schemas/               # Separate Pydantic v2 input/output validation contracts
│   ├── services/              # Async notification dispatch & audit logging
│   ├── dependencies.py        # Depends() providers: DB sessions, pagination, JWT RBAC, ownership
│   └── main.py                # FastAPI entry point, CORS middleware, lifespan, exception handlers
├── tests/
│   └── test_queless_api.py    # Comprehensive end-to-end pytest suite
└── requirements.txt
```

## Database Schema (44 Related Tables)

1. **Identity & RBAC (6):** `roles`, `permissions`, `role_permissions`, `users`, `user_sessions`, `password_reset_tokens`
2. **SaaS Plans & Billing (7):** `subscription_plans`, `plan_features`, `promo_coupons`, `business_subscriptions`, `payment_methods`, `subscription_invoices`, `payment_transactions`
3. **Businesses & Branches (8):** `business_categories`, `businesses`, `business_settings`, `branches`, `branch_working_hours`, `branch_holidays`, `branch_counters`, `branch_amenities`
4. **Services & Staff (7):** `service_categories`, `services`, `branch_services`, `staff_profiles`, `staff_branch_assignments`, `staff_service_skills`, `staff_shifts`
5. **Digital Queues & Tokens (8):** `customer_profiles`, `queues`, `queue_tokens`, `token_status_history`, `token_check_ins`, `queue_pause_logs`, `walk_in_registrations`, `appointment_transfers`
6. **Notifications, Analytics & ML (8):** `notification_templates`, `notifications`, `customer_feedback`, `daily_branch_metrics`, `service_performance_metrics`, `audit_logs`, `ml_model_registry`, `wait_time_predictions`

## Async vs. Sync Design Rationale

- **Async routes (`async def`)** are used for I/O-bound database queries (`AsyncSession` via `aiosqlite`) and async notification dispatching (`await dispatch_queue_notification(...)`). When live token booking or tracking invokes ML inference, it offloads the CPU call via `await asyncio.to_thread(...)` so the event loop stays non-blocking.
- **Sync routes (`def`)** are used for CPU-bound `scikit-learn` ML inference (`POST /api/v1/ml/predict-wait-time`) and model retraining (`POST /api/v1/ml/retrain`) so FastAPI runs them in its AnyIO worker threadpool.

## Quick Start

### 1. Run the API Server & Web Dashboard
```bash
uvicorn app.main:app --reload
```
Built-in web interfaces & documentation are available automatically at:
- **Web Dashboard UI:** `http://127.0.0.1:8000/` (role-tailored navigation, live SSE queue updates, QR check-in passes)
- **Public Lobby TV Display:** `http://127.0.0.1:8000/display/1` (full-screen waiting room board with live SSE + audio chime)
- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **ReDoc:** `http://127.0.0.1:8000/redoc`

### 2. Seeded Demo Accounts
- **Super Admin:** `admin@queless.io` / `AdminPass123!`
- **Business Owner:** `owner@careplus.io` / `OwnerPass123!`
- **Staff:** `staff@careplus.io` / `StaffPass123!`
- **Customer:** `customer@example.com` / `CustomerPass123!`

### 3. Run the Test Suite
```bash
pytest -v
```
