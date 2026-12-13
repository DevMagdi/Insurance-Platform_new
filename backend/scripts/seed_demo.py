"""Seed the public demo: one login per seat, and a small book that looks like a working office.

Why a second seed instead of `app.seed`: that one builds a *rich* dataset (six companies, a pipeline per rep,
hundreds of rows) because it exists to exercise the UI and the reports. A public demo needs the opposite — a
small set a reviewer can hold in their head. Two datasets with two purposes, so two scripts.

What this seeds, and why each one:

* one login per seat: `admin` (system_admin, the one the owner signs in with), `manager` (sales_manager), `cs`
  (customer_service), `rep` + `telesales` (sales_rep), and `am` (account_manager — the non-sales seat the
  assignment change exists for);
* three client companies with contacts, insured people and one issued policy;
* **ten leads** spread across the five board columns, with the word «ديمو» nowhere in them: the first version
  seeded three leads named «ليد الديمو — …» and a client named «شركة الديمو للتجارة», so a reviewer read the
  word demo three times on one board and every card truncated to the same stub;
* four requests, with first responses on time, late, and one still inside its window, so the SLA number on
  the dashboard and the insurer table on the reports screen are computed from a real mix instead of 0-of-1.

Two modes, same data:

* **empty database** → seeds everything;
* **database that already has users** (the live demo, whose Postgres is never re-created) → *tops up*: the old
  «ديمو» rows are removed, everything else is inserted only if its natural key (client name, lead mobile,
  request number, policy number) is missing. That is what lets a redeploy refresh a demo nobody can shell into.

Every value is synthetic. The password comes from `SEED_PASSWORD` and the script refuses to run without it:
a demo that ships a known default credential is the defect this guard exists to prevent.

Usage:  SEED_PASSWORD='…' python scripts/seed_demo.py
"""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, date, datetime, timedelta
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
from app.models.requests import RequestMessage, RequestNumberCounter, ServiceRequest
from app.seed import DOC_REQUIREMENTS, INSURANCE_TYPES, LOST_REASONS, _insurers
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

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

#: The old demo rows. Named once, so the top-up mode can find and remove exactly these and nothing else.
LEGACY_LEAD_PREFIX = "ليد الديمو"
LEGACY_CLIENT_NAME = "شركة الديمو للتجارة"

#: name, contact, contact title, mobile, email, owner seat
CLIENTS: tuple[tuple[str, str, str, str, str, str], ...] = (
    ("شركة النيل للتجارة والتوزيع", "هالة عبد الرحمن", "مدير الموارد البشرية", "01000000001", "hr@nile-trading.test", "rep"),
    ("مصنع الدلتا للأغذية", "محمود سعيد", "مدير إداري", "01000000011", "hr@delta-foods.test", "rep"),
    ("مجموعة الشرق للمقاولات", "نهى كامل", "مسؤولة التأمين", "01000000012", "insurance@east-group.test", "am"),
)

#: company, contact, title, mobile, stage, owner seat (None = the unassigned pool), headcount, budget,
#: insurance type, follow-up in days (None = no follow-up), needs
LEADS: tuple[tuple[str, str, str, str, LeadStatus, str | None, int, str, str, int | None, str], ...] = (
    (
        "شركة النيل للتجارة والتوزيع",
        "هالة عبد الرحمن",
        "مدير الموارد البشرية",
        "01000000002",
        LeadStatus.CONTACTED,
        "rep",
        25,
        "120000",
        "medical",
        2,
        "تجديد الوثيقة الطبية لـ25 موظفًا، ومقارنة العرض الحالي مع عرضين آخرين.",
    ),
    (
        "مجموعة الشرق للمقاولات",
        "نهى كامل",
        "مسؤولة التأمين",
        "01000000003",
        LeadStatus.CONTACTED,
        "am",
        40,
        "300000",
        "medical",
        3,
        "تجديد سنوي لـ40 مهندسًا بمواقع المشاريع، مع تغطية إصابات العمل.",
    ),
    (
        "مصنع الدلتا للأغذية",
        "محمود سعيد",
        "مدير إداري",
        "01000000004",
        LeadStatus.NEW,
        None,
        120,
        "450000",
        "medical",
        1,
        "طلب عرض سعر لوثيقة طبية جماعية لعمال المصنع.",
    ),
    (
        "شركة الأمل للشحن الدولي",
        "طارق فؤاد",
        "مدير العمليات",
        "01000000005",
        LeadStatus.NEW,
        "rep",
        60,
        "260000",
        "medical",
        1,
        "وثيقة طبية للسائقين والمخازن، والتجديد بعد شهرين.",
    ),
    (
        "سلسلة صيدليات النور",
        "د. أمينة رشاد",
        "المدير التنفيذي",
        "01000000006",
        LeadStatus.MEETING_SCHEDULED,
        "rep",
        85,
        "380000",
        "medical",
        4,
        "اجتماع الأسبوع القادم لمراجعة تغطية 85 صيدليًا.",
    ),
    (
        "شركة سيناء للخدمات البترولية",
        "عمرو الشاذلي",
        "مدير المشتريات",
        "01000000007",
        LeadStatus.QUOTE_SENT,
        "rep",
        210,
        "950000",
        "medical",
        5,
        "عرض مُرسل لـ210 موظفًا، بانتظار موافقة الإدارة المالية.",
    ),
    (
        "مطاعم بيت الكشري",
        "سامح عبد الله",
        "المالك",
        "01000000008",
        LeadStatus.QUOTE_SENT,
        "am",
        35,
        "90000",
        "medical",
        6,
        "عرض مُرسل لتغطية 35 عاملًا بثلاثة فروع.",
    ),
    (
        "شركة النور للاستثمار العقاري",
        "هشام لطفي",
        "مدير الموارد البشرية",
        "01000000009",
        LeadStatus.MEETING_SCHEDULED,
        "manager",
        55,
        "240000",
        "life",
        7,
        "اجتماع لعرض وثيقة حياة جماعية لـ55 موظفًا.",
    ),
    (
        "مدرسة المستقبل الدولية",
        "سلمى منير",
        "المدير المالي",
        "01000000010",
        LeadStatus.CONTACTED,
        "rep",
        90,
        "300000",
        "medical",
        2,
        "تغطية طبية للمدرسين والإداريين قبل بداية الترم الثاني.",
    ),
    (
        "شركة الدقهلية للنسيج",
        "فتحي رجب",
        "مدير المصنع",
        "01000000013",
        LeadStatus.NEW,
        None,
        300,
        "700000",
        "medical",
        3,
        "طلب عرض سعر لوثيقة طبية لعمال خطوط الإنتاج.",
    ),
)

#: number, client name, subject, description, channel, priority, status, hours ago, first-response minutes
#: (None = still unanswered), assigned seat, overdue
REQUESTS: tuple[tuple[int, str, str, str, Channel, RequestPriority, RequestStatus, int, int | None, str, bool], ...] = (
    (
        1001,
        "شركة النيل للتجارة والتوزيع",
        "إضافة موظف جديد للوثيقة",
        "العميل يطلب إضافة موظف جديد إلى وثيقة النيل الطبية من أول الشهر.",
        Channel.WHATSAPP,
        RequestPriority.NORMAL,
        RequestStatus.IN_PROGRESS,
        6,
        35,
        "cs",
        False,
    ),
    (
        1002,
        "مجموعة الشرق للمقاولات",
        "تجديد الوثيقة الطبية قبل نهاية الشهر",
        "العميل يطلب تجديد الوثيقة لـ40 مهندسًا، ويسأل عن فرق القسط بعد إضافة مواقع جديدة.",
        Channel.WHATSAPP,
        RequestPriority.URGENT,
        RequestStatus.WAITING_INSURER,
        26,
        20,
        "cs",
        False,
    ),
    (
        1003,
        "شركة النيل للتجارة والتوزيع",
        "إضافة مولود جديد للتغطية",
        "العميل اتصل لإضافة مولود جديد لوثيقة موظف، وبعت صورة شهادة الميلاد.",
        Channel.CALL,
        RequestPriority.NORMAL,
        RequestStatus.NEW,
        3,
        None,
        "cs",
        False,
    ),
    (
        1004,
        "مصنع الدلتا للأغذية",
        "استفسار عن تغطية الأسنان",
        "العميل يسأل هل تغطية الأسنان ضمن الوثيقة الحالية، وطلب مقارنة مع عرض شركة أخرى.",
        Channel.EMAIL,
        RequestPriority.NORMAL,
        RequestStatus.IN_PROGRESS,
        50,
        300,
        "cs",
        True,
    ),
)

#: client name -> (contact name, contact mobile). Read instead of `client.contacts`: touching a lazy
#: relationship inside an async seed raises MissingGreenlet, and the seed already owns this data.
CONTACT_BY_CLIENT: dict[str, tuple[str, str]] = {row[0]: (row[1], row[3]) for row in CLIENTS}

POLICY_NO = "NILE-GRP-2026-014"


async def _masters(session: AsyncSession) -> tuple[dict[str, Role], dict[str, Permission]]:
    """Permissions, roles, lookup tables and the SLA/business-hours rows a screen needs to open."""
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

    for code, name, name_en in _insurers():
        session.add(Insurer(code=code, name=name, name_en=name_en or code.upper()))
    for code, name, name_en in INSURANCE_TYPES:
        row = InsuranceType(code=code, name=name, name_en=name_en)
        session.add(row)
        for idx, doc_name in enumerate(DOC_REQUIREMENTS.get(code, [])):
            session.add(DocumentRequirement(insurance_type=row, name=doc_name, is_required=True, sort_order=idx))
    session.add(LostReason(name=LOST_REASONS[0], sort_order=0))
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
    return roles, perms


async def _users(session: AsyncSession, roles: dict[str, Role], password_hash: str) -> dict[str, User]:
    users: dict[str, User] = {}
    for local, role_code, full_name in SEATS:
        user = User(email=f"{local}@{DOMAIN}", password_hash=password_hash, full_name=full_name, role=roles[role_code])
        session.add(user)
        users[local] = user
    await session.flush()
    return users


async def _ensure_clients(session: AsyncSession, users: dict[str, User], today: date) -> dict[str, Client]:
    out: dict[str, Client] = {}
    for name, contact, title, mobile, email, owner in CLIENTS:
        client = (await session.execute(select(Client).where(Client.name == name))).scalar_one_or_none()
        if client is None:
            client = Client(
                type=ClientType.COMPANY,
                name=name,
                status=ClientStatus.ACTIVE,
                account_owner_id=users[owner].id,
                since_date=today - timedelta(days=120),
            )
            session.add(client)
            await session.flush()
        out[name] = client
        phone = normalize_mobile(mobile)
        has_contact = (await session.execute(select(func.count(ClientContact.id)).where(ClientContact.client_id == client.id))).scalar_one()
        if not has_contact:
            session.add(
                ClientContact(
                    client_id=client.id,
                    name=contact,
                    title=title,
                    mobile=phone,
                    email=email,
                    is_primary=True,
                )
            )
    await session.flush()
    return out


async def _ensure_insured(session: AsyncSession, clients: dict[str, Client], today: date) -> None:
    for index, (name, client) in enumerate(clients.items(), start=1):
        ref = f"EMP-{index:03d}"
        exists = (await session.execute(select(func.count(InsuredPerson.id)).where(InsuredPerson.external_ref == ref))).scalar_one()
        if exists:
            continue
        session.add(
            InsuredPerson(
                client_id=client.id,
                name=f"موظف {name.split()[1] if len(name.split()) > 1 else name}",
                mobile=normalize_mobile(f"011000000{index:02d}"),
                department="المالية",
                job_title="محاسب",
                coverage_status=CoverageStatus.ACTIVE,
                coverage_start=today - timedelta(days=60),
                coverage_end=today + timedelta(days=305),
                external_ref=ref,
            )
        )
    await session.flush()


async def _ensure_policy(
    session: AsyncSession, client: Client, insurer: Insurer, insurance_type: InsuranceType, today: date, now: datetime
) -> Policy:
    policy = (await session.execute(select(Policy).where(Policy.policy_no == POLICY_NO))).scalar_one_or_none()
    if policy is None:
        policy = Policy(
            client_id=client.id,
            insurer_id=insurer.id,
            insurance_type_id=insurance_type.id,
            policy_no=POLICY_NO,
            start_date=today - timedelta(days=60),
            end_date=today + timedelta(days=305),
            premium_amount=Decimal("240000"),
            payment_plan=PaymentPlan.MONTHLY,
            commission_rate=Decimal("5.00"),
            status=PolicyStatus.ISSUED,
            issued_at=now - timedelta(days=60),
            headcount=25,
        )
        session.add(policy)
        await session.flush()
        session.add(
            IssuingCase(
                client_id=client.id,
                insurer_id=insurer.id,
                insurance_type_id=insurance_type.id,
                stage=IssuingStage.ISSUED,
                headcount=25,
                premium_amount=policy.premium_amount,
                started_at=now - timedelta(days=70),
            )
        )
    return policy


async def _ensure_leads(
    session: AsyncSession,
    users: dict[str, User],
    types: dict[str, InsuranceType],
    now: datetime,
) -> list[Lead]:
    created: list[Lead] = []
    for name, contact, title, mobile, status, owner, headcount, budget, type_code, followup_days, needs in LEADS:
        phone = normalize_mobile(mobile)
        existing = (await session.execute(select(Lead).where(Lead.mobile == phone))).scalar_one_or_none()
        if existing is not None:
            created.append(existing)
            continue
        lead = Lead(
            type=ClientType.COMPANY,
            name=name,
            contact_name=contact,
            contact_title=title,
            mobile=phone,
            status=status,
            assigned_to=users[owner].id if owner else None,
            insurance_type_id=types[type_code].id,
            headcount=headcount,
            budget=Decimal(budget),
            needs_text=needs,
            next_followup_at=now + timedelta(days=followup_days) if followup_days is not None else None,
            created_by=users["manager"].id,
        )
        session.add(lead)
        created.append(lead)
    await session.flush()
    return created


async def _ensure_requests(
    session: AsyncSession,
    users: dict[str, User],
    clients: dict[str, Client],
    insurer: Insurer,
    insurance_type: InsuranceType,
    now: datetime,
) -> list[ServiceRequest]:
    out: list[ServiceRequest] = []
    for number, client_name, subject, description, channel, priority, status, hours_ago, first_minutes, seat, overdue in REQUESTS:
        request = (await session.execute(select(ServiceRequest).where(ServiceRequest.number == number))).scalar_one_or_none()
        if request is not None:
            # a live demo's rows were seeded before the first response was modelled at all: fill it in so the
            # SLA tile is computed from a real answer instead of 0-of-1
            if request.first_response_at is None and first_minutes is not None:
                request.first_response_at = request.created_at + timedelta(minutes=first_minutes)
                request.is_overdue = overdue
                if request.sla_due_at is None:
                    request.sla_due_at = request.created_at + timedelta(minutes=240)
            out.append(request)
            continue
        created_at = now - timedelta(hours=hours_ago)
        client = clients[client_name]
        contact_name, contact_mobile = CONTACT_BY_CLIENT[client_name]
        request = ServiceRequest(
            number=number,
            client_id=client.id,
            insurer_id=insurer.id,
            insurance_type_id=insurance_type.id,
            channel=channel,
            subject=subject,
            description=description,
            contact_name=contact_name,
            contact_mobile=normalize_mobile(contact_mobile),
            status=status,
            priority=priority,
            assigned_to=users[seat].id,
            created_at=created_at,
            updated_at=created_at + timedelta(minutes=first_minutes or 15),
            last_activity_at=created_at + timedelta(minutes=first_minutes or 15),
            sla_due_at=created_at
            + timedelta(
                minutes={RequestPriority.URGENT: 30, RequestPriority.HIGH: 60, RequestPriority.NORMAL: 240, RequestPriority.LOW: 720}[
                    priority
                ]
            ),
            first_response_at=created_at + timedelta(minutes=first_minutes) if first_minutes is not None else None,
            is_overdue=overdue,
        )
        session.add(request)
        await session.flush()
        session.add(
            RequestMessage(
                request_id=request.id,
                direction=MessageDirection.IN,
                channel=channel,
                body=description,
                sender_ref=contact_name,
                external_id=f"demo-{number}-in",
                created_at=created_at,
            )
        )
        if first_minutes is not None:
            session.add(
                RequestMessage(
                    request_id=request.id,
                    direction=MessageDirection.OUT,
                    channel=channel,
                    body="استلمنا طلبك، بنراجعه مع الشركة ونرجعلك بالتفاصيل النهاردة.",
                    author_id=users[seat].id,
                    external_id=f"demo-{number}-out",
                    created_at=created_at + timedelta(minutes=first_minutes),
                )
            )
        out.append(request)
    await session.flush()
    return out


async def _ensure_activities(session: AsyncSession, users: dict[str, User], leads: list[Lead], now: datetime) -> None:
    """A timeline on the first two leads only: an empty timeline is honest, a fake one everywhere is noise."""
    for lead in leads[:2]:
        count = (await session.execute(select(func.count(LeadActivity.id)).where(LeadActivity.lead_id == lead.id))).scalar_one()
        if count:
            continue
        session.add(
            LeadActivity(
                lead_id=lead.id,
                type=ActivityType.NOTE,
                body="اتصلنا بالعميل وطلب مقارنة بين عرضين قبل القرار.",
                actor_id=users["rep"].id,
                occurred_at=now - timedelta(hours=3),
            )
        )
    first = leads[0]
    has_meeting = (await session.execute(select(func.count(LeadMeeting.id)).where(LeadMeeting.lead_id == first.id))).scalar_one()
    if not has_meeting:
        session.add(
            LeadMeeting(
                lead_id=first.id,
                scheduled_at=now + timedelta(days=3),
                location="أونلاين",
                created_by=users["rep"].id,
            )
        )
    await session.flush()


async def _ensure_portal(session: AsyncSession, client: Client, roles: dict[str, Role], password_hash: str) -> None:
    email = "portal@nile-trading.test"
    owner = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if owner is None:
        owner = User(email=email, password_hash=password_hash, full_name="هالة عبد الرحمن", role=roles["client_owner"])
        session.add(owner)
        await session.flush()
        session.add(ClientPortalUser(user_id=owner.id, client_id=client.id, portal_role=PortalRole.OWNER, full_name=owner.full_name))


async def _drop_legacy_demo_rows(session: AsyncSession) -> int:
    """Remove the first seed's «ديمو» records — and only those, matched by name."""
    ids = list((await session.execute(select(Lead.id).where(Lead.name.like(f"{LEGACY_LEAD_PREFIX}%")))).scalars())
    if not ids:
        return 0
    await session.execute(delete(LeadActivity).where(LeadActivity.lead_id.in_(ids)))
    await session.execute(delete(LeadMeeting).where(LeadMeeting.lead_id.in_(ids)))
    await session.execute(delete(Lead).where(Lead.id.in_(ids)))
    await session.flush()
    return len(ids)


async def seed_demo() -> dict[str, object]:
    password = os.environ.get("SEED_PASSWORD", "").strip()
    if len(password) < 10:
        raise SystemExit("SEED_PASSWORD must be set to at least 10 characters — a demo must not ship a known credential")

    maker = get_sessionmaker()
    async with maker() as session:
        existing_users = int((await session.execute(select(func.count(User.id)))).scalar_one())
        now = datetime.now(UTC)
        today = now.date()
        password_hash = await hash_password_async(password)

        if existing_users:
            # ---- top-up mode: a deployed demo whose database is never re-created ----
            roles = {code: (await session.execute(select(Role).where(Role.code == code))).scalar_one() for code in P.DEFAULT_ROLES}
            users = {
                local: (await session.execute(select(User).where(User.email == f"{local}@{DOMAIN}"))).scalar_one() for local, _, _ in SEATS
            }
            removed = await _drop_legacy_demo_rows(session)
            legacy_client = (await session.execute(select(Client).where(Client.name == LEGACY_CLIENT_NAME))).scalar_one_or_none()
            if legacy_client is not None:
                legacy_client.name = CLIENTS[0][0]
                legacy_client.account_owner_id = users["rep"].id
            clients = await _ensure_clients(session, users, today)
            types = {row.code: row for row in (await session.execute(select(InsuranceType))).scalars()}
            insurer = (await session.execute(select(Insurer).order_by(Insurer.code))).scalars().first()
            assert insurer is not None, "the demo database has no insurers — run the fresh seed first"
            leads = await _ensure_leads(session, users, types, now)
            await _ensure_insured(session, clients, today)
            await _ensure_policy(session, clients[CLIENTS[0][0]], insurer, types[InsuranceTypeCode.MEDICAL.value], today, now)
            requests = await _ensure_requests(session, users, clients, insurer, types[InsuranceTypeCode.MEDICAL.value], now)
            await _ensure_activities(session, users, leads, now)
            await _ensure_portal(session, clients[CLIENTS[0][0]], roles, password_hash)
            await session.commit()
            return {"mode": "top-up", "removed_legacy_leads": removed, "leads": len(leads), "requests": len(requests)}

        # ---- fresh database ----
        roles, _ = await _masters(session)
        users = await _users(session, roles, password_hash)
        clients = await _ensure_clients(session, users, today)
        types = {row.code: row for row in (await session.execute(select(InsuranceType))).scalars()}
        insurer = (await session.execute(select(Insurer).order_by(Insurer.code))).scalars().first()
        assert insurer is not None, "the fresh seed inserts the insurer register above"
        await _ensure_insured(session, clients, today)
        await _ensure_policy(session, clients[CLIENTS[0][0]], insurer, types[InsuranceTypeCode.MEDICAL.value], today, now)
        leads = await _ensure_leads(session, users, types, now)
        requests = await _ensure_requests(session, users, clients, insurer, types[InsuranceTypeCode.MEDICAL.value], now)
        await _ensure_activities(session, users, leads, now)
        await _ensure_portal(session, clients[CLIENTS[0][0]], roles, password_hash)
        await session.commit()
        return {
            "mode": "fresh",
            "leads": len(leads),
            "requests": len(requests),
            "logins": [f"{local}@{DOMAIN}" for local, _, _ in SEATS] + ["portal@nile-trading.test"],
        }


def main() -> None:
    result = asyncio.run(seed_demo())
    print(f"demo seeded ({result['mode']})")
    print(f"  leads: {result['leads']} · requests: {result['requests']}")
    if "removed_legacy_leads" in result:
        print(f"  removed legacy «ديمو» leads: {result['removed_legacy_leads']}")
    logins = result.get("logins") or []
    assert isinstance(logins, list)
    for email in logins:
        print(f"  login: {email}")
    print(f"  {TELESALES_NOTE}")


if __name__ == "__main__":
    main()
