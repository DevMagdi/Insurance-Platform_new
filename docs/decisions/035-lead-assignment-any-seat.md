# ADR-035 — Lead assignment to any internal seat except customer service (2026-12-13)

## Status
Accepted — office decision (Mo, 2026-12-13): «أي حد غير خدمة العملاء».

## Context
Assignment was manager-only and limited to `sales_rep` seats. That restriction was not a product choice;
it was a workaround for a visibility defect. `lead_predicate` decided visibility from the *scope mode*,
and a non-sales desk resolved to a mode whose lead predicate matched nothing. So a lead handed to that desk
left the unassigned pool, appeared on no board, and the manager was told "1 moved". R3 answered by refusing
the target.

The office does not work that way: a renewal belongs to account management, a service lead to service. The
refusal blocked real work while the defect it hid stayed in place.

## Decisions
1. **Visibility follows the holder, not the scope mode.** `lead_predicate` is now decided by the seat's own
   lead permissions: `leads.view_all` sees the pipeline, `leads.view_own`/`leads.view_assigned` see
   `assigned_to == me`, anything else sees nothing. `with_scope` applies the predicate for every mode,
   including `all` — skipping it for one mode was how a role with no lead permission could read every lead
   row the moment its client scope resolved to `all`.
2. **New permission `leads.view_assigned`** (account_manager). It reads only the leads assigned to me: a
   hand-over, not a book. `sales_rep` keeps `leads.view_own`; `customer_service` keeps no lead permission,
   because the office's rule is that the service desk works the inbox and not the pipeline.
3. **`_require_assignable` replaces `_require_rep`.** The target must be an active, non-deleted internal
   seat that carries a lead-reading permission and is not in `NON_ASSIGNABLE_ROLES`
   (`customer_service`). A portal login is refused: it is a client, and a lead carries internal notes about
   other clients. Every refusal is a 422 naming the field, because the caller is a picker.
4. **One rule, three readers.** The assignment service, the picker (`GET /leads/assignees`), the team board
   (`/sales/team`) and the lead importer's name lookup all read `permissions.LEAD_HOLDER_PERMISSIONS` +
   `NON_ASSIGNABLE_ROLES` through `repositories.leads.assignable_role_ids()`. A role name is a label; the
   matrix is the rule, so a custom role granted `leads.view_all` from screen 15 can hold a lead without this
   code knowing its name.
5. **The board lists every seat that can hold a lead**, with its role, and the picker is a separate endpoint
   rather than a reuse of `/sales/team`: that payload answers "how is the pipeline", not "who may take this".
6. **Migration 0012 carries the permission as data** for databases that are already deployed and will never
   re-run `app.seed`.

## Consequences
- Ownership eligibility no longer implies anything about visibility. Widening who may *own* a lead did not
  widen who may *see* or *assign* one: verified by test that a non-rep holder gets 404 on a colleague's
  lead, 404 on its activities, 0 rows when filtering by another seat, and 403 on `/sales/team`.
- The roster flag `TeamMemberOut.accepts_leads` now reads the same matrix, so the picker and the API agree.
- `docs/STATUS.md` §2 is superseded by this ADR: the paragraph describing `_require_rep`'s
  `leads.view_own` requirement is history, not behaviour.
