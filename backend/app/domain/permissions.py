"""Fine-grained permissions and the default role → permission matrix (spec §6)."""

from __future__ import annotations

from typing import Final

# Permission slugs (must match `permissions.code` in the DB and the frontend route guards).
LEADS_VIEW_OWN: Final = "leads.view_own"
LEADS_VIEW_ALL: Final = "leads.view_all"
#: a seat that is not in sales but can still be handed a lead (customer service, account manager). It
#: grants exactly one thing: the leads *assigned to me*. That is what makes "assign to anyone" safe — the
#: holder sees the lead without gaining the sales book, and the lead stops being invisible the moment it
#: leaves the rep pool (which is the failure R3 was trying to prevent from the other direction).
LEADS_VIEW_ASSIGNED: Final = "leads.view_assigned"
LEADS_ASSIGN: Final = "leads.assign"
LEADS_CONVERT: Final = "leads.convert"
REQUESTS_VIEW: Final = "requests.view"
REQUESTS_MANAGE: Final = "requests.manage"
CALLS_LISTEN: Final = "calls.listen"
CLIENTS_VIEW_OWN: Final = "clients.view_own"
CLIENTS_VIEW_ALL: Final = "clients.view_all"
CLIENTS_MANAGE: Final = "clients.manage"
INSURED_MANAGE: Final = "insured.manage"
POLICIES_VIEW: Final = "policies.view"
POLICIES_MANAGE: Final = "policies.manage"
COMMISSIONS_VIEW: Final = "commissions.view"
REPORTS_VIEW: Final = "reports.view"
REPORTS_EXPORT: Final = "reports.export"
# R10 (ADR-030): the money layer has its own gate. There is deliberately no `finance.manage`: posting and
# voiding are *different* powers (one writes history, the other takes it back), and the office wanted the
# second one to be the rarer one.
FINANCE_VIEW: Final = "finance.view"
FINANCE_POST: Final = "finance.post"
FINANCE_VOID: Final = "finance.void"
#: Score-8 (ADR-033): closing/reopening a finance month, and posting into one once closed
FINANCE_PERIOD_CLOSE: Final = "finance.period_close"
COMMISSIONS_MANAGE: Final = "commissions.manage"
REPORTS_EXECUTIVE: Final = "reports.executive"
USERS_MANAGE: Final = "users.manage"
SETTINGS_MANAGE: Final = "settings.manage"
# Derived, never stored in `role_permissions`: granted implicitly to portal accounts
# (their rows are pinned to one client by Scope) so the SPA can gate its portal routes.
PORTAL_ACCESS: Final = "portal.access"

ALL_PERMISSIONS: Final[tuple[str, ...]] = (
    LEADS_VIEW_OWN,
    LEADS_VIEW_ALL,
    LEADS_VIEW_ASSIGNED,
    LEADS_ASSIGN,
    LEADS_CONVERT,
    REQUESTS_VIEW,
    REQUESTS_MANAGE,
    CALLS_LISTEN,
    CLIENTS_VIEW_OWN,
    CLIENTS_VIEW_ALL,
    CLIENTS_MANAGE,
    INSURED_MANAGE,
    POLICIES_VIEW,
    POLICIES_MANAGE,
    COMMISSIONS_VIEW,
    REPORTS_VIEW,
    REPORTS_EXPORT,
    FINANCE_VIEW,
    FINANCE_POST,
    FINANCE_VOID,
    FINANCE_PERIOD_CLOSE,
    COMMISSIONS_MANAGE,
    REPORTS_EXECUTIVE,
    USERS_MANAGE,
    SETTINGS_MANAGE,
)  # NOTE: PORTAL_ACCESS is derived (see services/auth.issue_tokens)

ROLE_PERMISSIONS: Final[dict[str, tuple[str, ...]]] = {
    "system_admin": ALL_PERMISSIONS,
    "sales_manager": (
        LEADS_VIEW_ALL,
        LEADS_ASSIGN,
        LEADS_CONVERT,
        REQUESTS_VIEW,
        REQUESTS_MANAGE,
        CALLS_LISTEN,
        CLIENTS_VIEW_ALL,
        CLIENTS_MANAGE,
        INSURED_MANAGE,
        POLICIES_VIEW,
        POLICIES_MANAGE,
        COMMISSIONS_VIEW,
        REPORTS_VIEW,
        REPORTS_EXPORT,
        FINANCE_VIEW,
        FINANCE_POST,
        FINANCE_VOID,
        FINANCE_PERIOD_CLOSE,
        COMMISSIONS_MANAGE,
        REPORTS_EXECUTIVE,
        SETTINGS_MANAGE,
    ),
    "sales_rep": (LEADS_VIEW_OWN, LEADS_CONVERT, CLIENTS_VIEW_OWN, CLIENTS_MANAGE, INSURED_MANAGE),
    # Customer service keeps the inbox and never the pipeline: the office asked for assignment "to anyone
    # except customer service", so that seat carries no lead permission at all (see NON_ASSIGNABLE_ROLES).
    "customer_service": (REQUESTS_VIEW, REQUESTS_MANAGE, CALLS_LISTEN),
    "account_manager": (
        REQUESTS_VIEW,
        REQUESTS_MANAGE,
        CALLS_LISTEN,
        LEADS_VIEW_ASSIGNED,
        CLIENTS_VIEW_ALL,
        INSURED_MANAGE,
        POLICIES_VIEW,
        COMMISSIONS_VIEW,
        REPORTS_VIEW,
        FINANCE_VIEW,
    ),
    # Portal roles carry no staff permissions; their access is scoped by client id (see Scope).
    "client_owner": (),
    "client_contact": (),
}

#: permissions that make a seat able to *see* a lead it was handed. A role holding none of them cannot
#: hold a lead: assignment would move the row somewhere its own holder is blind to it.
LEAD_HOLDER_PERMISSIONS: Final[tuple[str, ...]] = (LEADS_VIEW_OWN, LEADS_VIEW_ALL, LEADS_VIEW_ASSIGNED)

#: seats that may not hold a lead even though they are staff. Customer service is the office's own rule
#: (the service desk works the inbox, not the pipeline); it is a product decision, so it is written down once
#: here and read by the assign service, the picker and the team board instead of being repeated three times.
NON_ASSIGNABLE_ROLES: Final[tuple[str, ...]] = ("customer_service",)

#: portal logins are clients, not staff. A lead carries internal sales notes, other clients' comparisons and
#: the rep's own reasoning, so it may never be parked on an account that signs in from outside the office.
PORTAL_ROLES: Final[tuple[str, ...]] = ("client_owner", "client_contact")

DEFAULT_ROLES: Final[dict[str, str]] = {
    "system_admin": "مدير النظام",
    "sales_manager": "مدير مبيعات",
    "sales_rep": "بياع",
    "customer_service": "خدمة عملاء",
    "account_manager": "مدير حساب",
    "client_owner": "صاحب شركة العميل (بوابة)",
    "client_contact": "جهة اتصال العميل (بوابة)",
}
