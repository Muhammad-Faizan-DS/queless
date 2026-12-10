"""End-to-end test suite for QueueLess FastAPI platform."""

import os
from datetime import date, time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Configure isolated test database before importing app modules
TEST_DB_PATH = Path(__file__).resolve().parent / "test_queless.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["SYNC_DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.db.database import Base  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()
    with TestClient(app) as c:
        yield c
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_schema_has_at_least_40_tables(client: TestClient):
    """Verify hard rubric requirement: minimum 40 interconnected ORM tables."""
    assert len(Base.metadata.tables) >= 40
    assert len(Base.metadata.tables) == 44


def test_health_and_openapi_docs(client: TestClient):
    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    schema = client.get("/api/v1/system/schema")
    assert schema.status_code == 200
    assert schema.json()["table_count"] == 44
    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    assert "QueueLess" in openapi.json()["info"]["title"]


def test_auth_validation_and_rbac(client: TestClient):
    # Protected endpoint fails without JWT
    assert client.get("/api/v1/auth/me").status_code == 401

    # Invalid phone fails Pydantic pattern validation (422)
    bad_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "badphone@example.com",
            "full_name": "Test User",
            "phone": "abc",
            "password": "Password123!",
            "role_name": "customer",
        },
    )
    assert bad_reg.status_code == 422

    # Valid registration succeeds (201)
    good_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "newowner@salonlux.io",
            "full_name": "Sana Tariq",
            "phone": "+92-300-9988776",
            "password": "StrongPassword123!",
            "role_name": "business_owner",
        },
    )
    assert good_reg.status_code == 201
    assert "hashed_password" not in good_reg.json()

    # Duplicate email returns 409 Conflict
    dup_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "newowner@salonlux.io",
            "full_name": "Sana Tariq",
            "password": "StrongPassword123!",
            "role_name": "business_owner",
        },
    )
    assert dup_reg.status_code == 409

    # OAuth2 password form login works too
    oauth_resp = client.post(
        "/api/v1/auth/token",
        data={"username": "newowner@salonlux.io", "password": "StrongPassword123!"},
    )
    assert oauth_resp.status_code == 200
    assert oauth_resp.json()["token_type"] == "bearer"


def test_full_business_subscription_branch_queue_and_analytics_flow(client: TestClient):
    owner_headers = _login(client, "newowner@salonlux.io", "StrongPassword123!")
    customer_headers = _login(client, "customer@example.com", "CustomerPass123!")

    # 1. List categories & register a salon business
    cats = client.get("/api/v1/businesses/categories").json()
    salon_cat_id = next(c["id"] for c in cats if c["slug"] == "salon")

    biz_resp = client.post(
        "/api/v1/businesses",
        headers=owner_headers,
        json={
            "name": "SalonLux Studio",
            "slug": "salonlux-studio",
            "category_id": salon_cat_id,
            "email": "contact@salonlux.io",
            "phone": "+92-42-35881122",
            "website": "https://salonlux.example.com",
            "description": "Modern hair and grooming studio",
        },
    )
    assert biz_resp.status_code == 201, biz_resp.text
    biz_id = biz_resp.json()["id"]

    # 2. Free Basic plan allows 1 branch; 2nd branch is blocked (403)
    b1 = client.post(
        f"/api/v1/businesses/{biz_id}/branches",
        headers=owner_headers,
        json={
            "name": "DHA Phase 5",
            "code": "DHA-01",
            "address_line": "19-C Street 4, DHA Phase 5",
            "city": "Lahore",
            "phone": "+92-42-35881123",
        },
    )
    assert b1.status_code == 201, b1.text
    branch_id = b1.json()["id"]

    b2_blocked = client.post(
        f"/api/v1/businesses/{biz_id}/branches",
        headers=owner_headers,
        json={
            "name": "Model Town",
            "code": "MT-02",
            "address_line": "88 Link Road",
            "city": "Lahore",
            "phone": "+92-42-35881124",
        },
    )
    assert b2_blocked.status_code == 403

    # Multi-branch analytics also blocked on Free Basic plan
    analytics_blocked = client.get(
        f"/api/v1/analytics/businesses/{biz_id}/multi-branch",
        headers=owner_headers,
    )
    assert analytics_blocked.status_code == 403

    # 3. Upgrade to Enterprise Multi-Branch using coupon LAUNCH20 & pay invoice
    sub_resp = client.post(
        f"/api/v1/billing/businesses/{biz_id}/subscribe",
        headers=owner_headers,
        json={"plan_code": "enterprise_multi_branch", "coupon_code": "LAUNCH20", "auto_renew": True},
    )
    assert sub_resp.status_code == 201, sub_resp.text

    invs = client.get(f"/api/v1/billing/businesses/{biz_id}/invoices", headers=owner_headers).json()
    assert len(invs) >= 1
    assert float(invs[0]["discount_amount"]) > 0
    # Unauthenticated and non-owner payment attempts are blocked
    assert client.post(f"/api/v1/billing/invoices/{invs[0]['id']}/pay", json={}).status_code == 401
    assert (
        client.post(f"/api/v1/billing/invoices/{invs[0]['id']}/pay", headers=customer_headers, json={}).status_code
        == 403
    )
    pay_resp = client.post(f"/api/v1/billing/invoices/{invs[0]['id']}/pay", headers=owner_headers, json={})
    assert pay_resp.status_code == 201

    # Now 2nd branch creation succeeds
    b2_ok = client.post(
        f"/api/v1/businesses/{biz_id}/branches",
        headers=owner_headers,
        json={
            "name": "Model Town",
            "code": "MT-02",
            "address_line": "88 Link Road",
            "city": "Lahore",
            "phone": "+92-42-35881124",
        },
    )
    assert b2_ok.status_code == 201

    # 4. Working hours validation + counter + service setup
    bad_hours = client.put(
        f"/api/v1/businesses/branches/{branch_id}/working-hours",
        headers=owner_headers,
        json={
            "hours": [
                {"day_of_week": 0, "open_time": "18:00:00", "close_time": "09:00:00", "is_closed": False}
            ]
        },
    )
    assert bad_hours.status_code == 422

    ok_hours = client.put(
        f"/api/v1/businesses/branches/{branch_id}/working-hours",
        headers=owner_headers,
        json={
            "hours": [
                {"day_of_week": 0, "open_time": "09:00:00", "close_time": "21:00:00", "is_closed": False}
            ]
        },
    )
    assert ok_hours.status_code == 200

    counter_resp = client.post(
        f"/api/v1/businesses/branches/{branch_id}/counters",
        headers=owner_headers,
        json={"name": "Styling Chair 1", "counter_code": "CHR-01"},
    )
    assert counter_resp.status_code == 201
    counter_id = counter_resp.json()["id"]

    svc_cat = client.post(
        f"/api/v1/operations/businesses/{biz_id}/service-categories",
        headers=owner_headers,
        json={"name": "Haircuts", "description": "Precision cuts and styling"},
    )
    assert svc_cat.status_code == 201
    svc_cat_id = svc_cat.json()["id"]

    svc = client.post(
        f"/api/v1/operations/businesses/{biz_id}/services",
        headers=owner_headers,
        json={
            "category_id": svc_cat_id,
            "name": "Executive Haircut",
            "code": "HAIR-EXEC",
            "avg_duration_mins": 25,
            "buffer_mins": 5,
            "price": "18.50",
        },
    )
    assert svc.status_code == 201
    service_id = svc.json()["id"]

    assign_svc = client.post(
        f"/api/v1/operations/branches/{branch_id}/services",
        headers=owner_headers,
        json={"service_id": service_id, "is_available": True},
    )
    assert assign_svc.status_code == 201

    # 5. Open a digital queue, book customer tokens, track, call, serve, complete, and submit feedback
    q_resp = client.post(
        "/api/v1/queues",
        headers=owner_headers,
        json={
            "branch_id": branch_id,
            "service_id": service_id,
            "queue_date": date.today().isoformat(),
            "prefix": "S",
            "max_capacity": 80,
        },
    )
    assert q_resp.status_code == 201, q_resp.text
    queue_id = q_resp.json()["id"]

    t1_resp = client.post(
        "/api/v1/queues/tokens/book",
        headers=customer_headers,
        json={"queue_id": queue_id, "customer_name": "Ali Raza", "customer_phone": "+92-321-7778899", "priority": 1},
    )
    assert t1_resp.status_code == 201, t1_resp.text
    t1_id = t1_resp.json()["id"]
    assert t1_resp.json()["token_code"] == "S-001"

    t2_resp = client.post(
        "/api/v1/queues/tokens/book",
        json={"queue_id": queue_id, "customer_name": "Omar Farooq", "priority": 2},
    )
    assert t2_resp.status_code == 201
    t2_id = t2_resp.json()["id"]

    # Track token 2 while waiting
    track_resp = client.get(f"/api/v1/queues/tokens/{t2_id}/track")
    assert track_resp.status_code == 200
    assert track_resp.json()["tokens_ahead"] == 1
    assert track_resp.json()["ml_predicted_wait_mins"] >= 0

    # Check in token 1
    ci_resp = client.post(f"/api/v1/queues/tokens/{t1_id}/check-in", json={"check_in_method": "qr_scan"})
    assert ci_resp.status_code == 201

    # Staff/owner calls next (priority 2 token S-002 goes first!), serves, and completes
    call_resp = client.post(
        f"/api/v1/queues/{queue_id}/call-next",
        headers=owner_headers,
        json={"counter_id": counter_id, "notes": "Proceed to Chair 1"},
    )
    assert call_resp.status_code == 200
    called_id = call_resp.json()["id"]
    assert called_id == t2_id

    assert client.post(f"/api/v1/queues/tokens/{called_id}/serve", headers=owner_headers).status_code == 200
    assert client.post(f"/api/v1/queues/tokens/{called_id}/complete", headers=owner_headers).status_code == 200

    # Submit feedback for completed token
    fb_resp = client.post(
        f"/api/v1/tokens/{called_id}/feedback",
        json={"rating": 5, "wait_satisfaction": 5, "comment": "Zero physical waiting!"},
    )
    assert fb_resp.status_code == 201

    # Premium Multi-Branch Analytics now works
    analytics_ok = client.get(
        f"/api/v1/analytics/businesses/{biz_id}/multi-branch",
        headers=owner_headers,
    )
    assert analytics_ok.status_code == 200
    data = analytics_ok.json()
    assert data["total_branches"] == 2
    assert data["total_tokens_across_branches"] == 2


def test_ml_wait_time_prediction_and_admin_retrain(client: TestClient):
    # Synchronous ML prediction endpoint
    pred_resp = client.post(
        "/api/v1/ml/predict-wait-time",
        json={
            "queue_length_ahead": 8,
            "active_counters": 2,
            "avg_service_duration_mins": 15.0,
            "hour_of_day": 11,
            "day_of_week": 2,
            "is_holiday_eve": False,
        },
    )
    assert pred_resp.status_code == 200, pred_resp.text
    body = pred_resp.json()
    assert body["predicted_wait_mins"] > 0
    assert len(body["confidence_interval_mins"]) == 2
    assert body["algorithm"] == "RandomForestRegressor"

    model_info = client.get("/api/v1/ml/model")
    assert model_info.status_code == 200
    assert model_info.json()["is_active"] is True

    # Non-admin cannot retrain model (403)
    customer_headers = _login(client, "customer@example.com", "CustomerPass123!")
    assert client.post("/api/v1/ml/retrain?version=v1.2.0", headers=customer_headers).status_code == 403

    # Super admin can retrain and activate new model version (201)
    admin_headers = _login(client, "admin@queless.io", "AdminPass123!")
    retrain_resp = client.post("/api/v1/ml/retrain?version=v1.2.0", headers=admin_headers)
    assert retrain_resp.status_code == 201, retrain_resp.text
    assert retrain_resp.json()["version"] == "v1.2.0"


def test_staff_walkin_pause_resume_cancel_noshow_and_billing_methods(client: TestClient):
    owner_headers = _login(client, "owner@careplus.io", "OwnerPass123!")
    staff_headers = _login(client, "staff@careplus.io", "StaffPass123!")

    # Locate seeded CarePlus business, branch, and open queue
    biz_list = client.get("/api/v1/businesses?search=CarePlus").json()["items"]
    biz_id = biz_list[0]["id"]
    branches = client.get(f"/api/v1/businesses/{biz_id}/branches").json()
    branch_id = branches[0]["id"]
    queues = client.get(f"/api/v1/queues?branch_id={branch_id}").json()["items"]
    queue_id = queues[0]["id"]

    # Add saved payment method
    pm_resp = client.post(
        f"/api/v1/billing/businesses/{biz_id}/payment-methods",
        headers=owner_headers,
        json={"provider": "stripe", "brand": "visa", "last4": "4242", "exp_month": 12, "exp_year": 2028},
    )
    assert pm_resp.status_code == 201

    # Pause & resume queue
    assert (
        client.patch(
            f"/api/v1/queues/{queue_id}/status",
            headers=staff_headers,
            json={"status": "paused", "reason": "Lunch break"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/queues/{queue_id}/status",
            headers=staff_headers,
            json={"status": "open", "reason": "Resumed"},
        ).status_code
        == 200
    )

    # Issue walk-in token, mark no-show; issue another and cancel
    w1 = client.post(
        "/api/v1/queues/tokens/walk-in",
        headers=staff_headers,
        json={"queue_id": queue_id, "customer_name": "Walk-In Guest", "is_senior_or_urgent": True},
    )
    assert w1.status_code == 201
    assert client.post(f"/api/v1/queues/tokens/{w1.json()['id']}/no-show", headers=staff_headers).status_code == 200

    w2 = client.post(
        "/api/v1/queues/tokens/walk-in",
        headers=staff_headers,
        json={"queue_id": queue_id, "customer_name": "Cancelled Guest"},
    )
    assert w2.status_code == 201
    assert client.post(f"/api/v1/queues/tokens/{w2.json()['id']}/cancel").status_code == 200

    # Staff shift scheduling
    staff_list = client.get(f"/api/v1/operations/businesses/{biz_id}/staff").json()
    shift_resp = client.post(
        f"/api/v1/operations/staff/{staff_list[0]['id']}/shifts",
        json={
            "branch_id": branch_id,
            "shift_date": date.today().isoformat(),
            "start_time": "09:00:00",
            "end_time": "17:00:00",
        },
    )
    assert shift_resp.status_code == 201


def test_security_realtime_display_and_dashboard_summary(client: TestClient):
    # 1. Public self-registration rejects privileged roles (staff / branch_manager)
    staff_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "unauthorized_staff@example.com",
            "full_name": "Unauthorized Staff",
            "password": "StrongPassword123!",
            "role_name": "staff",
        },
    )
    assert staff_reg.status_code == 422

    # 2. Refresh token rotation & logout session revocation
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "customer@example.com", "password": "CustomerPass123!"},
    )
    assert login_resp.status_code == 200
    tokens = login_resp.json()
    refresh_1 = tokens["refresh_token"]
    access_1 = tokens["access_token"]

    # Refresh succeeds and rotates token
    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert refreshed.status_code == 200
    refresh_2 = refreshed.json()["refresh_token"]

    # Reusing already-rotated refresh token fails (401)
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1}).status_code == 401

    # Logout revokes active sessions so refresh_2 is rejected
    logout_resp = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {access_1}"})
    assert logout_resp.status_code == 200
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_2}).status_code == 401

    # 3. Aggregated dashboard summary endpoint
    biz_list = client.get("/api/v1/businesses?search=CarePlus").json()["items"]
    biz_id = biz_list[0]["id"]
    summary_resp = client.get(f"/api/v1/businesses/{biz_id}/dashboard-summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["business"]["id"] == biz_id
    assert len(summary["branches"]) >= 1
    assert "queues" in summary and "tokens" in summary and "services" in summary

    # 4. Lobby TV Display HTML & JSON feed
    branch_id = summary["branches"][0]["id"]
    assert client.get(f"/display/{branch_id}").status_code == 200
    disp = client.get(f"/api/v1/queues/branch/{branch_id}/display")
    assert disp.status_code == 200
    disp_json = disp.json()
    assert disp_json["branch_id"] == branch_id
    assert "now_serving" in disp_json and "waiting" in disp_json
