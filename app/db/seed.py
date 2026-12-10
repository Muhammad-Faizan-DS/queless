"""Database table creation and idempotent starter seed data for QueueLess."""

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.orm import Session

import app.models  # noqa: F401 - ensures all 44 ORM models register on Base.metadata
from app.core.security import hash_password
from app.db.database import Base, SyncSessionLocal, sync_engine
from app.ml.wait_time_model import train_wait_time_model
from app.models.analytics_ml import (
    CustomerFeedback,
    DailyBranchMetric,
    MLModelRegistry,
    Notification,
    NotificationTemplate,
)
from app.models.billing import (
    BusinessSubscription,
    PlanFeature,
    PromoCoupon,
    SubscriptionInvoice,
    SubscriptionPlan,
)
from app.models.business import (
    Branch,
    BranchAmenity,
    BranchCounter,
    BranchWorkingHour,
    Business,
    BusinessCategory,
    BusinessSetting,
)
from app.models.identity import Permission, Role, RolePermission, User
from app.models.operations import (
    BranchService,
    Service,
    ServiceCategory,
    StaffBranchAssignment,
    StaffProfile,
    StaffServiceSkill,
)
from app.models.queue import (
    CustomerProfile,
    Queue,
    QueueToken,
    TokenCheckIn,
    TokenStatusHistory,
)


def init_db_and_seed(db: Session | None = None) -> None:
    """Create all 44 database tables and insert starter reference/demo records idempotently."""
    Base.metadata.create_all(bind=sync_engine)

    owns_session = db is None
    session = db or SyncSessionLocal()
    try:
        if session.query(Role).count() == 0:
            _seed_roles_and_permissions(session)

        if session.query(SubscriptionPlan).count() == 0:
            _seed_plans_and_coupons(session)

        if session.query(BusinessCategory).count() == 0:
            _seed_business_categories(session)

        if session.query(MLModelRegistry).count() == 0:
            _seed_ml_model(session)

        if session.query(User).count() == 0:
            _seed_demo_workspace(session)

        if session.query(QueueToken).count() == 0:
            _seed_rich_demo_activity(session)

        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        if owns_session:
            session.close()


def _seed_roles_and_permissions(session: Session) -> None:
    roles = {
        "super_admin": Role(name="super_admin", description="Platform administrator"),
        "business_owner": Role(name="business_owner", description="Business owner managing branches and billing"),
        "branch_manager": Role(name="branch_manager", description="Manager overseeing a branch"),
        "staff": Role(name="staff", description="Service counter staff managing live queues"),
        "customer": Role(name="customer", description="End customer booking and tracking tokens"),
    }
    session.add_all(roles.values())
    session.flush()

    perms = [
        Permission(code="manage_business", description="Create and update business profiles"),
        Permission(code="manage_branches", description="Manage branches, hours, and counters"),
        Permission(code="manage_queues", description="Call, serve, complete, and pause queues"),
        Permission(code="view_analytics", description="Access branch and multi-branch analytics"),
        Permission(code="book_tokens", description="Book and track digital queue tokens"),
    ]
    session.add_all(perms)
    session.flush()

    for perm in perms:
        session.add(RolePermission(role_id=roles["super_admin"].id, permission_id=perm.id))
        session.add(RolePermission(role_id=roles["business_owner"].id, permission_id=perm.id))
    session.add(RolePermission(role_id=roles["staff"].id, permission_id=perms[2].id))
    session.add(RolePermission(role_id=roles["customer"].id, permission_id=perms[4].id))


def _seed_plans_and_coupons(session: Session) -> None:
    free = SubscriptionPlan(
        code="free_basic",
        name="Free Basic",
        description="Starter plan for single-location small businesses.",
        monthly_price=0.00,
        currency="USD",
        max_branches=1,
        max_staff=3,
        max_daily_tokens=100,
        analytics_enabled=False,
        ml_prediction_enabled=True,
    )
    pro = SubscriptionPlan(
        code="pro_monthly",
        name="Pro Monthly",
        description="Growing businesses needing multi-staff, SMS alerts, and analytics.",
        monthly_price=29.00,
        currency="USD",
        max_branches=3,
        max_staff=20,
        max_daily_tokens=1000,
        analytics_enabled=True,
        ml_prediction_enabled=True,
    )
    enterprise = SubscriptionPlan(
        code="enterprise_multi_branch",
        name="Enterprise Multi-Branch",
        description="Unlimited branches, premium analytics, and priority ML wait-time forecasting.",
        monthly_price=99.00,
        currency="USD",
        max_branches=50,
        max_staff=250,
        max_daily_tokens=20000,
        analytics_enabled=True,
        ml_prediction_enabled=True,
    )
    session.add_all([free, pro, enterprise])
    session.flush()

    session.add_all(
        [
            PlanFeature(plan_id=free.id, feature_key="digital_queues", feature_value="true", description="Online token booking"),
            PlanFeature(plan_id=pro.id, feature_key="branch_analytics", feature_value="true", description="Detailed branch KPIs"),
            PlanFeature(plan_id=enterprise.id, feature_key="multi_branch_hq", feature_value="true", description="Cross-branch analytics"),
        ]
    )
    session.add(
        PromoCoupon(
            code="LAUNCH20",
            discount_percent=20,
            max_redemptions=500,
            is_active=True,
        )
    )


def _seed_business_categories(session: Session) -> None:
    categories = [
        BusinessCategory(slug="clinic", name="Clinic & Healthcare", description="Medical clinics and dental practices"),
        BusinessCategory(slug="salon", name="Salon & Spa", description="Hair salons, barbershops, and spas"),
        BusinessCategory(slug="laboratory", name="Diagnostic Laboratory", description="Pathology and blood-test labs"),
        BusinessCategory(slug="repair_shop", name="Repair Shop", description="Auto, electronics, and appliance repair"),
        BusinessCategory(slug="service_center", name="Service Center", description="Customer support and utility centers"),
    ]
    session.add_all(categories)
    session.flush()


def _seed_ml_model(session: Session) -> None:
    metrics = train_wait_time_model(version="v1.0.0", n_samples=1200)
    session.add(
        MLModelRegistry(
            model_name=str(metrics["model_name"]),
            version=str(metrics["version"]),
            algorithm=str(metrics["algorithm"]),
            mae_minutes=float(metrics["mae_minutes"]),
            r2_score=float(metrics["r2_score"]),
            training_samples=int(metrics["training_samples"]),
            artifact_path=str(metrics["artifact_path"]),
            is_active=True,
        )
    )
    session.flush()


def _seed_demo_workspace(session: Session) -> None:
    roles = {r.name: r for r in session.query(Role).all()}
    clinic_cat = session.query(BusinessCategory).filter(BusinessCategory.slug == "clinic").first()
    free_plan = session.query(SubscriptionPlan).filter(SubscriptionPlan.code == "free_basic").first()

    admin = User(
        email="admin@queless.io",
        full_name="QueueLess Admin",
        phone="+92-300-0000001",
        hashed_password=hash_password("AdminPass123!"),
        role_id=roles["super_admin"].id,
        is_active=True,
        is_verified=True,
    )
    owner = User(
        email="owner@careplus.io",
        full_name="Dr. Zara Malik",
        phone="+92-300-1112233",
        hashed_password=hash_password("OwnerPass123!"),
        role_id=roles["business_owner"].id,
        is_active=True,
        is_verified=True,
    )
    staff_user = User(
        email="staff@careplus.io",
        full_name="Nurse Hamza Tariq",
        phone="+92-300-4445566",
        hashed_password=hash_password("StaffPass123!"),
        role_id=roles["staff"].id,
        is_active=True,
        is_verified=True,
    )
    customer_user = User(
        email="customer@example.com",
        full_name="Ali Raza",
        phone="+92-321-7778899",
        hashed_password=hash_password("CustomerPass123!"),
        role_id=roles["customer"].id,
        is_active=True,
        is_verified=True,
    )
    session.add_all([admin, owner, staff_user, customer_user])
    session.flush()

    session.add(CustomerProfile(user_id=customer_user.id, loyalty_points=25))

    biz = Business(
        name="CarePlus Medical Clinic",
        slug="careplus-medical-clinic",
        category_id=clinic_cat.id,
        owner_id=owner.id,
        email="hello@careplus.io",
        phone="+92-42-35760000",
        website="https://careplus.example.com",
        description="Smart digital queue clinic for general consultations and diagnostics.",
    )
    session.add(biz)
    session.flush()

    session.add(BusinessSetting(business_id=biz.id, allow_walk_ins=True, allow_online_booking=True))
    now = datetime.now(timezone.utc)
    session.add(
        BusinessSubscription(
            business_id=biz.id,
            plan_id=free_plan.id,
            status="active",
            current_period_start=now,
            current_period_end=now + timedelta(days=30),
        )
    )

    branch = Branch(
        business_id=biz.id,
        name="Gulberg Main Clinic",
        code="GLB-01",
        address_line="42-B Main Boulevard, Gulberg III",
        city="Lahore",
        country="Pakistan",
        phone="+92-42-35760001",
    )
    session.add(branch)
    session.flush()

    for day in range(6):
        session.add(
            BranchWorkingHour(
                branch_id=branch.id,
                day_of_week=day,
                open_time=time(9, 0),
                close_time=time(20, 0),
                is_closed=False,
            )
        )
    session.add(
        BranchWorkingHour(
            branch_id=branch.id,
            day_of_week=6,
            open_time=time(9, 0),
            close_time=time(14, 0),
            is_closed=True,
        )
    )

    counter = BranchCounter(branch_id=branch.id, name="Consultation Room 1", counter_code="RM-01")
    session.add(counter)
    session.add(BranchAmenity(branch_id=branch.id, name="Free Wi-Fi", details="Guest network in waiting lounge"))
    session.flush()

    svc_cat = ServiceCategory(business_id=biz.id, name="Consultations", description="Outpatient doctor visits")
    session.add(svc_cat)
    session.flush()

    svc = Service(
        category_id=svc_cat.id,
        name="General Physician Checkup",
        code="GP-CHK",
        description="15-minute general outpatient consultation",
        avg_duration_mins=15,
        buffer_mins=5,
        price=20.00,
    )
    session.add(svc)
    session.flush()

    session.add(BranchService(branch_id=branch.id, service_id=svc.id, is_available=True))

    staff = StaffProfile(
        user_id=staff_user.id,
        business_id=biz.id,
        employee_code="EMP-001",
        job_title="Queue Coordinator",
    )
    session.add(staff)
    session.flush()

    session.add(
        StaffBranchAssignment(
            staff_id=staff.id,
            branch_id=branch.id,
            default_counter_id=counter.id,
            is_primary=True,
        )
    )
    session.add(StaffServiceSkill(staff_id=staff.id, service_id=svc.id, proficiency_level=5))

    session.add(
        NotificationTemplate(
            business_id=biz.id,
            event_type="token_called",
            channel="push",
            subject="Your Turn at CarePlus",
            body_template="Token {token_code} is now called to {counter_name}.",
        )
    )

    session.add(
        Queue(
            branch_id=branch.id,
            service_id=svc.id,
            queue_date=date.today(),
            prefix="A",
            max_capacity=150,
            status="open",
        )
    )
    session.flush()


def _seed_rich_demo_activity(session: Session) -> None:
    """Populate realistic tokens, feedback, notifications, and a Pro multi-branch salon."""
    now = datetime.now(timezone.utc)
    today = date.today()

    careplus_q = session.query(Queue).first()
    careplus_branch = session.query(Branch).first()
    careplus_counter = session.query(BranchCounter).first()
    careplus_staff = session.query(StaffProfile).first()
    customer_user = session.query(User).filter(User.email == "customer@example.com").first()
    customer_profile = session.query(CustomerProfile).first()

    if careplus_q:
        demo_tokens = [
            (1, "A-001", "Sara Nadeem", "+92-300-2101122", "online", 1, "completed", 12, 10),
            (2, "A-002", "Usman Qureshi", "+92-321-3304455", "walk_in", 1, "completed", 15, 14),
            (3, "A-003", "Hina Farooq", "+92-333-4405566", "online", 2, "serving", 18, 16),
            (4, "A-004", "Kamran Siddiqui", "+92-345-5506677", "online", 1, "called", 10, None),
            (5, "A-005", "Ali Raza", "+92-321-7778899", "online", 1, "waiting", 14, None),
            (6, "A-006", "Fatima Zahra", "+92-301-8809900", "online", 3, "waiting", 21, None),
        ]
        for num, code, cname, cphone, chan, prio, st, est, act in demo_tokens:
            tok = QueueToken(
                queue_id=careplus_q.id,
                customer_id=customer_profile.id if cname == "Ali Raza" and customer_profile else None,
                assigned_staff_id=careplus_staff.id if st in {"completed", "serving", "called"} and careplus_staff else None,
                counter_id=careplus_counter.id if st in {"completed", "serving", "called"} and careplus_counter else None,
                token_number=num,
                token_code=code,
                customer_name=cname,
                customer_phone=cphone,
                booking_channel=chan,
                priority=prio,
                status=st,
                estimated_wait_mins=est,
                actual_wait_mins=act,
                called_at=now - timedelta(minutes=20) if st in {"completed", "serving", "called"} else None,
                serving_started_at=now - timedelta(minutes=12) if st in {"completed", "serving"} else None,
                completed_at=now - timedelta(minutes=2) if st == "completed" else None,
            )
            session.add(tok)
            session.flush()
            session.add(
                TokenStatusHistory(
                    token_id=tok.id,
                    from_status=None,
                    to_status=st,
                    reason="Seeded demo activity",
                )
            )
            if st == "completed":
                session.add(
                    CustomerFeedback(
                        token_id=tok.id,
                        rating=5 if num == 1 else 4,
                        wait_satisfaction=5,
                        comment="Smooth digital queue experience!" if num == 1 else "Quick checkup.",
                    )
                )
            if num == 5 and customer_user:
                session.add(TokenCheckIn(token_id=tok.id, check_in_method="qr_scan"))
                session.add(
                    Notification(
                        user_id=customer_user.id,
                        token_id=tok.id,
                        channel="push",
                        recipient=customer_user.email,
                        message=f"Token {code} confirmed at Gulberg Main Clinic. Estimated wait: {est} mins.",
                        status="sent",
                    )
                )

        careplus_q.current_serving_number = 3
        careplus_q.last_issued_number = 6

        if careplus_branch:
            for offset, (tot, comp, ns, canc, avg_w, rate) in enumerate(
                [
                    (18, 16, 1, 1, 14.2, 4.4),
                    (22, 20, 1, 1, 16.5, 4.3),
                    (27, 25, 1, 1, 18.0, 4.6),
                    (24, 22, 1, 1, 15.8, 4.5),
                    (31, 28, 2, 1, 19.4, 4.2),
                    (29, 27, 1, 1, 17.1, 4.7),
                    (6, 2, 0, 0, 15.0, 4.5),
                ]
            ):
                m_date = today - timedelta(days=6 - offset)
                if (
                    session.query(DailyBranchMetric)
                    .filter(
                        DailyBranchMetric.branch_id == careplus_branch.id,
                        DailyBranchMetric.metric_date == m_date,
                    )
                    .first()
                    is None
                ):
                    session.add(
                        DailyBranchMetric(
                            branch_id=careplus_branch.id,
                            metric_date=m_date,
                            total_tokens=tot,
                            completed_tokens=comp,
                            no_show_tokens=ns,
                            cancelled_tokens=canc,
                            avg_wait_mins=avg_w,
                            avg_rating=rate,
                        )
                    )

    # Second multi-branch Pro business: GlowUp Hair & Grooming Salon
    owner = session.query(User).filter(User.email == "owner@careplus.io").first()
    salon_cat = session.query(BusinessCategory).filter(BusinessCategory.slug == "salon").first()
    pro_plan = session.query(SubscriptionPlan).filter(SubscriptionPlan.code == "pro_monthly").first()

    if owner and salon_cat and pro_plan and session.query(Business).filter(Business.slug == "glowup-salon").first() is None:
        salon = Business(
            name="GlowUp Hair & Grooming Salon",
            slug="glowup-salon",
            category_id=salon_cat.id,
            owner_id=owner.id,
            email="bookings@glowup.io",
            phone="+92-42-35890011",
            website="https://glowup.example.com",
            description="Multi-branch modern salon with live chair queues.",
        )
        session.add(salon)
        session.flush()

        session.add(BusinessSetting(business_id=salon.id, allow_walk_ins=True, allow_online_booking=True))
        sub = BusinessSubscription(
            business_id=salon.id,
            plan_id=pro_plan.id,
            status="active",
            current_period_start=now,
            current_period_end=now + timedelta(days=30),
        )
        session.add(sub)
        session.flush()

        session.add(
            SubscriptionInvoice(
                subscription_id=sub.id,
                invoice_number="INV-GLOW-0001",
                amount_due=29.00,
                discount_amount=0.00,
                amount_paid=29.00,
                status="paid",
                due_date=now + timedelta(days=7),
                paid_at=now,
            )
        )

        br1 = Branch(
            business_id=salon.id,
            name="DHA Phase 5 Studio",
            code="DHA-01",
            address_line="19-C Street 4, DHA Phase 5",
            city="Lahore",
            phone="+92-42-35890012",
        )
        br2 = Branch(
            business_id=salon.id,
            name="MM Alam Flagship",
            code="MMA-02",
            address_line="74 MM Alam Road, Gulberg",
            city="Lahore",
            phone="+92-42-35890013",
        )
        session.add_all([br1, br2])
        session.flush()

        c1 = BranchCounter(branch_id=br1.id, name="Styling Chair 1", counter_code="CH-01")
        c2 = BranchCounter(branch_id=br2.id, name="VIP Suite A", counter_code="VIP-A")
        session.add_all([c1, c2])

        sc = ServiceCategory(business_id=salon.id, name="Hair & Styling", description="Cuts, styling, and grooming")
        session.add(sc)
        session.flush()

        svc1 = Service(
            category_id=sc.id,
            name="Signature Haircut",
            code="HAIR-SIG",
            avg_duration_mins=25,
            buffer_mins=5,
            price=25.00,
        )
        session.add(svc1)
        session.flush()

        session.add_all(
            [
                BranchService(branch_id=br1.id, service_id=svc1.id, is_available=True),
                BranchService(branch_id=br2.id, service_id=svc1.id, is_available=True),
            ]
        )

        q1 = Queue(branch_id=br1.id, service_id=svc1.id, queue_date=today, prefix="S", current_serving_number=1, last_issued_number=2, status="open")
        q2 = Queue(branch_id=br2.id, service_id=svc1.id, queue_date=today, prefix="M", current_serving_number=1, last_issued_number=2, status="open")
        session.add_all([q1, q2])
        session.flush()

        session.add_all(
            [
                QueueToken(queue_id=q1.id, token_number=1, token_code="S-001", customer_name="Zainab Imran", booking_channel="online", priority=1, status="completed", estimated_wait_mins=10, actual_wait_mins=8),
                QueueToken(queue_id=q1.id, token_number=2, token_code="S-002", customer_name="Saadullah Khan", booking_channel="online", priority=1, status="waiting", estimated_wait_mins=18),
                QueueToken(queue_id=q2.id, token_number=1, token_code="M-001", customer_name="Maham Tariq", booking_channel="walk_in", priority=1, status="serving", estimated_wait_mins=5, actual_wait_mins=5),
                QueueToken(queue_id=q2.id, token_number=2, token_code="M-002", customer_name="Hassan Raza", booking_channel="online", priority=2, status="waiting", estimated_wait_mins=15),
            ]
        )
