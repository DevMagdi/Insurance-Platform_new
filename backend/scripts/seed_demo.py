"""Seed one demo environment: the role logins the office asked for, and exactly one record per entity.

Why a second seed instead of `app.seed`: that one builds a *rich* dataset (six companies, a pipeline per rep,
hundreds of rows) because it exists to exercise the UI and the reports. A public demo needs the opposite — a
small, disposable set where every screen has one row and the owner of each row is obvious. Two datasets with
two purposes, so two scripts.

What this seeds, and why each one:

* one login per seat: `admin` (system_admin, the one he signs in with), `manager` (sales_manager), `cs`
  (customer_service), `rep` (sales_rep), `telesales` (sales_rep — the matrix has no telesales role, see
  `TELESALES_NOTE`), and `am` (account_manager, the non-sales seat the assignment change exists for);
* one client company with a contact and one insured person, one issued policy, one issuing case, one request
  with a message and an internal note, one meeting and one activity on the pipeline;
* three leads, chosen to make the new behaviour visible rather than to fill a column: one owned by the rep,
  one owned by the **account manager** (a non-rep owner — it must appear on that seat's board and stay
  invisible to the rep), and one sitting unassigned in the pool for the redistribute dialog.

Every value is synthetic. The password comes from `SEED_PASSWORD` and the script refuses to run without it:
a demo that ships a known default credential is the defect this guard exists to prevent.

Usage:  SEED_PASSWORD='...' python scripts/seed_demo.py
"""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.core.db import get_sessionmaker
from app.core.security import hash_password_async
from app.domain import permissions as P
from app.domain.enums import (
    ActivityType,
    Channel,
    ClientStatus,
    ClientType,
    CoverageStatus,
    InsuranceTypeCode,
    IssuingStage,
    LeadStatus,
    MessageDirection,
    PaymentPlan,
    PolicyStatus,
    PortalRole,
    RequestPriority,
    RequestStatus,
)
from app.domain.phone import normalize_mobile
from app.models.auth import ClientPortalUser, Permission, Role, User
from app.models.clients import Client, ClientContact, InsuredPerson
from app.models.leads import Lead, LeadActivity, LeadMeeting
from app.models.masters import (
    BusinessHoursRow,
    DocumentRequirement,
    FeatureFlag,
    InsuranceType,
    Insurer,
    LostReason,
    SlaPolicy,
)
from app.models.phase2 import IssuingCase, Policy
from app.models.requests import InternalNote, RequestMessage, RequestNumberCounter, ServiceRequest
from app.seed import DOC_REQUIREMENTS, INSURANCE_TYPES, LOST_REASONS, _insurers
from sqlalchemy import func, select

#: The permission matrix has no `telesales` role. A telesales agent is a phone-based seller who owns a book
#: and works leads, which is exactly `sales_rep`; inventing a role (or a permission) for a demo would be a
#: change to the product's authorization model dressed up as a fixture. Reported, not silently invented.
TELESALES_NOTE = "telesales → sales_rep (a phone seller owns a book and works leads; the matrix has no telesales seat)"

DOMAIN = "brokerhub.test"
SEATS: tuple[tuple[str, str, str], ...] = (
    # local part, role code, full name
    ("admin", "system_admin", "مدير النظام"),
    ("manager", "sales_manager", "مدير المبيعات"),
    ("telesales", "sales_rep", "أحمد تلي سيلز"),
    ("rep", "sales_rep", "كريم حسن"),
    ("cs", "customer_service", "منى خدمة العملاء"),
    ("am", "account_manager", "حسام مدير الحسابات"),
)


async def seed_demo() -> dict[str, object]:
    password = os.environ.get("SEED_PASSWORD", "").strip()
    if len(password) < 10:
        raise SystemExit("SEED_PASSWORD must be set to at least 10 characters — a demo must not ship a known credential")

    maker = get_sessionmaker()
    async with maker() as session:
        if int((await session.execute(select(func.count(User.id)))).scalar_one()):
            raise SystemExit("this database already has users — the demo seed runs on an empty database only")

        now = datetime.now(UTC)
        today = now.date()

        # ---- masters (a screen that needs a lookup table must not open empty) ----
        # Migration 0012 already inserts `leads.view_assigned` (a deployed database never re-runs a seed),
        # so the matrix is reconciled rather than blind-inserted: missing slugs are created, existing ones are
        # read back. A seed that assumed an empty `permissions` table failed on the first real deployment.
        existing = set((await session.execute(select(Permission.code))).scalars())
        perms: dict[str, Permission] = {}
        for code in P.ALL_PERMISSIONS:
            if code in existing:
                perms[code] = (await session.execute(select(Permission).where(Permission.code == code))).scalar_one()
            else:
                perms[code] = Permission(code=code, group=code.split(".")[0])
                session.add(perms[code])
        roles: dict[str, Role] = {}
        for code, name in P.DEFAULT_ROLES.items():
            role = Role(code=code, name=name, is_system=True)
            role.permissions = [perms[c] for c in P.ROLE_PERMISSIONS[code]]
            session.add(role)
            roles[code] = role
        await session.flush()

        password_hash = await hash_password_async(password)
        users: dict[str, User] = {}
        for local, role_code, full_name in SEATS:
            user = User(email=f"{local}@{DOMAIN}", password_hash=password_hash, full_name=full_name, role=roles[role_code])
            session.add(user)
            users[local] = user
        await session.flush()

        insurers: dict[str, Insurer] = {}
        for code, name, name_en in _insurers():
            row = Insurer(code=code, name=name, name_en=name_en or code.upper())
            session.add(row)
            insurers[code] = row
        types: dict[str, InsuranceType] = {}
        for code, name, name_en in INSURANCE_TYPES:
            row = InsuranceType(code=code, name=name, name_en=name_en)
            session.add(row)
            types[code] = row
            for idx, doc_name in enumerate(DOC_REQUIREMENTS.get(code, [])):
                session.add(DocumentRequirement(insurance_type=row, name=doc_name, is_required=True, sort_order=idx))
        lost = LostReason(name=LOST_REASONS[0], sort_order=0)
        session.add(lost)
        for priority, (first, resolution) in {
            RequestPriority.URGENT: (30, 240),
            RequestPriority.HIGH: (60, 480),
            RequestPriority.NORMAL: (240, 1440),
            RequestPriority.LOW: (720, 4320),
        }.items():
            session.add(SlaPolicy(priority=priority, first_response_minutes=first, resolution_minutes=resolution, warn_before_minutes=45))
        for weekday in range(7):
            session.add(
                BusinessHoursRow(
                    weekday=weekday,
                    open_time=datetime.strptime("09:00", "%H:%M").time(),
                    close_time=datetime.strptime("18:00", "%H:%M").time(),
                    is_open=weekday not in {4, 5},
                )
            )
        for key, enabled, description in (
            ("phase2.enabled", True, "compat flag — the modules are always live (ADR-034)"),
            ("ai.enabled", False, "AI provider (transcription, summaries, suggested replies)"),
            ("whatsapp.enabled", True, "WhatsApp Cloud API"),
            ("telephony.enabled", True, "Call centre"),
        ):
            session.add(FeatureFlag(key=key, enabled=enabled, description=description))
        session.add(RequestNumberCounter(key="requests", last_value=1000))
        await session.flush()

        # ---- one client company, its contact and one insured person ----
        client = Client(
            type=ClientType.COMPANY,
            name="شركة الديمو للتجارة",
            status=ClientStatus.ACTIVE,
            account_owner_id=users["rep"].id,
            since_date=today - timedelta(days=120),
        )
        session.add(client)
        await session.flush()
        session.add(
            ClientContact(
                client_id=client.id,
                name="هالة مسؤولة الموارد البشرية",
                title="HR Manager",
                mobile=normalize_mobile("01000000001"),
                email="hr@demo-company.test",
                is_primary=True,
            )
        )
        session.add(
            InsuredPerson(
                client_id=client.id,
                name="موظف ديمو واحد",
                mobile=normalize_mobile("01100000001"),
                department="المالية",
                job_title="محاسب",
                coverage_status=CoverageStatus.ACTIVE,
                coverage_start=today - timedelta(days=60),
                coverage_end=today + timedelta(days=305),
                external_ref="EMP-DEMO-1",
            )
        )
        policy = Policy(
            client_id=client.id,
            insurer_id=next(iter(insurers.values())).id,
            insurance_type_id=types[InsuranceTypeCode.MEDICAL.value].id,
            policy_no="DEMO-GRP-0001",
            start_date=today - timedelta(days=60),
            end_date=today + timedelta(days=305),
            premium_amount=Decimal("240000"),
            payment_plan=PaymentPlan.MONTHLY,
            commission_rate=Decimal("5.00"),
            status=PolicyStatus.ISSUED,
            issued_at=now - timedelta(days=60),
            headcount=1,
        )
        session.add(policy)
        await session.flush()
        session.add(
            IssuingCase(
                client_id=client.id,
                insurer_id=policy.insurer_id,
                insurance_type_id=policy.insurance_type_id,
                stage=IssuingStage.ISSUED,
                assigned_to=users["cs"].id,
                headcount=1,
                premium_amount=policy.premium_amount,
                started_at=now - timedelta(days=70),
            )
        )

        # ---- one request with one message and one internal note ----
        request = ServiceRequest(
            number=1001,
            client_id=client.id,
            insurer_id=policy.insurer_id,
            insurance_type_id=policy.insurance_type_id,
            channel=Channel.WHATSAPP,
            subject="إضافة موظف جديد للوثيقة",
            description="العميل يطلب إضافة موظف جديد إلى وثيقة طبية.",
            contact_name="هالة مسؤولة الموارد البشرية",
            contact_mobile=normalize_mobile("01000000001"),
            status=RequestStatus.IN_PROGRESS,
            priority=RequestPriority.NORMAL,
            assigned_to=users["cs"].id,
            created_at=now - timedelta(hours=6),
            updated_at=now - timedelta(hours=5),
            last_activity_at=now - timedelta(hours=5),
        )
        session.add(request)
        await session.flush()
        session.add(
            RequestMessage(
                request_id=request.id,
                direction=MessageDirection.IN,
                channel=Channel.WHATSAPP,
                body=request.description,
                sender_ref="واتساب العميل",
                external_id="wamid.demo_1001",
                created_at=now - timedelta(hours=6),
            )
        )
        session.add(InternalNote(request_id=request.id, author_id=users["cs"].id, body="بانتظار صورة البطاقة من العميل."))

        # ---- the pipeline: one rep-owned, one non-rep-owned, one in the pool ----
        rep_lead = Lead(
            type=ClientType.COMPANY,
            name="ليد الديمو — عند البياع",
            contact_name="مسؤول مشتريات",
            mobile=normalize_mobile("01000000002"),
            status=LeadStatus.CONTACTED,
            assigned_to=users["rep"].id,
            insurance_type_id=types[InsuranceTypeCode.MEDICAL.value].id,
            headcount=25,
            budget=Decimal("120000"),
            next_followup_at=now + timedelta(days=2),
            created_by=users["manager"].id,
        )
        am_lead = Lead(
            type=ClientType.COMPANY,
            name="ليد الديمو — عند مدير الحساب",
            contact_name="مسؤول التجديد",
            mobile=normalize_mobile("01000000003"),
            # CONTACTED, not NEGOTIATION: the Kanban has five columns (new/contacted/meeting/quote/won) and a
            # negotiation lead has no column, so it would only exist in the list — the demo's whole point is
            # that this lead is visible on the non-rep seat's own board.
            status=LeadStatus.CONTACTED,
            assigned_to=users["am"].id,
            insurance_type_id=types[InsuranceTypeCode.MEDICAL.value].id,
            headcount=40,
            budget=Decimal("300000"),
            created_by=users["manager"].id,
        )
        pool_lead = Lead(
            type=ClientType.COMPANY,
            name="ليد الديمو — في حوض غير المُسند",
            contact_name="مسؤول جديد",
            mobile=normalize_mobile("01000000004"),
            status=LeadStatus.NEW,
            assigned_to=None,
            created_by=users["manager"].id,
        )
        session.add_all([rep_lead, am_lead, pool_lead])
        await session.flush()

        session.add(
            LeadActivity(
                lead_id=rep_lead.id,
                type=ActivityType.NOTE,
                body="اتصلنا بالعميل وطلب عرض سعر.",
                actor_id=users["rep"].id,
                occurred_at=now - timedelta(hours=3),
            )
        )
        session.add(
            LeadMeeting(
                lead_id=rep_lead.id,
                scheduled_at=now + timedelta(days=3),
                location="أونلاين",
                created_by=users["rep"].id,
            )
        )

        # ---- one portal login for the demo company ----
        owner = User(
            email="portal@demo-company.test",
            password_hash=password_hash,
            full_name="هالة مسؤولة الموارد البشرية",
            role=roles["client_owner"],
        )
        session.add(owner)
        await session.flush()
        session.add(ClientPortalUser(user_id=owner.id, client_id=client.id, portal_role=PortalRole.OWNER, full_name=owner.full_name))

        await session.commit()

        return {
            "logins": [f"{local}@{DOMAIN}" for local, _, _ in SEATS] + [owner.email],
            "leads": {"rep": str(rep_lead.id), "account_manager": str(am_lead.id), "pool": str(pool_lead.id)},
            "telesales_note": TELESALES_NOTE,
        }


def main() -> None:
    result = asyncio.run(seed_demo())
    print("demo seeded")
    for email in result["logins"]:  # type: ignore[union-attr]
        print(f"  login: {email}")
    print(f"  {result['telesales_note']}")
    print(f"  leads: {result['leads']}")


if __name__ == "__main__":
    main()
