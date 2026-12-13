"""Assignment to any internal seat — and the lead staying visible and workable for whoever holds it.

The office asked for one thing: a manager must be able to hand a lead to anyone, at any time, from the
dashboard. The first version of this pipeline allowed that and lost the lead — it left the unassigned pool,
no board showed it (the boards filtered on `assigned_to` inside a scope that gave a non-sales desk nothing),
and the manager was told "1 moved". The fix was not to narrow who may receive; it was to make the visibility
rule follow the holder. These tests hold both halves:

* any active staff seat except customer service is a legal target (sales rep, manager, admin, account
  manager) — the office's own rule, «أي حد غير خدمة العملاء»;
* the seat that receives a lead can read it, work it, and cannot read anything else;
* a target that could never read the row (a portal login) or that would drop out of every queue (a suspended
  seat) is refused, by name, before anything moves.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from app.core.db import get_sessionmaker
from app.domain.enums import ActivityType, ClientType, LeadStatus
from app.models.leads import Lead, LeadActivity
from sqlalchemy import select

from tests.helpers import login

MANAGER = "manager@brokerhub.test"
ADMIN = "admin@brokerhub.test"
CS = "cs@brokerhub.test"
AM = "am@brokerhub.test"
REP_A = "rep_a@brokerhub.test"
REP_B = "rep_b@brokerhub.test"


async def _lead(client: Any, auth: dict[str, str], lead_id: str) -> dict[str, Any]:
    response = await client.get(f"/api/v1/leads/{lead_id}", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_assign_answer_names_the_new_owner(client, ids: dict[str, dict[str, str]]) -> None:
    """The response used to carry the previous holder's name while the row was already correct.

    `_apply_assignment` set `assigned_to` and flushed, but the `assignee` relationship on the same object
    still pointed at the old seat, and that object is what the endpoint serializes. The database and the
    next GET were right, so only a client trusting the response body saw the bug.
    """
    lead_id = ids["leads"]["ألف"]
    async with login(client, MANAGER) as auth:
        before = await _lead(client, auth, lead_id)
        assert before["assignee_id"] == ids["users"]["rep_a"]
        assigned = await client.post(f"/api/v1/leads/{lead_id}/assign", headers=auth, json={"assigned_to": ids["users"]["am"]})
        assert assigned.status_code == 200, assigned.text
        body = assigned.json()
        assert body["assignee_id"] == ids["users"]["am"]
        assert body["assignee_name"] == "Account Manager", "the response named the previous holder"
        # the next read agrees, which it always did
        assert (await _lead(client, auth, lead_id))["assignee_name"] == "Account Manager"


async def test_the_timeline_records_who_handed_the_lead_to_whom(client, ids: dict[str, dict[str, str]]) -> None:
    lead_id = ids["leads"]["ألف"]
    async with login(client, MANAGER) as auth:
        await client.post(f"/api/v1/leads/{lead_id}/assign", headers=auth, json={"assigned_to": ids["users"]["am"]})
        activities = (await client.get(f"/api/v1/leads/{lead_id}/activities", headers=auth)).json()
    assignment = next(row for row in activities if row["type"] == ActivityType.ASSIGNMENT.value)
    assert assignment["body"] == "reassigned: Rep A → Account Manager"
    # `from_name`/`to_name` ride along so the timeline can be written in the reader's language
    assert assignment["meta"] == {
        "from": ids["users"]["rep_a"],
        "to": ids["users"]["am"],
        "from_name": "Rep A",
        "to_name": "Account Manager",
        "via": "single",
    }


async def test_the_seat_that_received_the_lead_can_see_and_work_it(client, ids: dict[str, dict[str, str]]) -> None:
    """Visible *and* workable: the list, the board, the detail sheet, a note and a status move."""
    lead_id = ids["leads"]["ألف"]
    async with login(client, MANAGER) as auth:
        await client.post(f"/api/v1/leads/{lead_id}/assign", headers=auth, json={"assigned_to": ids["users"]["am"]})

    async with login(client, AM) as desk:
        assert (await client.get(f"/api/v1/leads/{lead_id}", headers=desk)).status_code == 200
        listing = (await client.get("/api/v1/leads?page_size=100", headers=desk)).json()
        assert [row["id"] for row in listing["items"]] == [lead_id]
        board = (await client.get("/api/v1/leads/board", headers=desk)).json()
        cards = [card for column in board["columns"] for card in column["items"]]
        assert [card["id"] for card in cards] == [lead_id], "the lead is not on the holder's board"
        assert (
            await client.post(f"/api/v1/leads/{lead_id}/activities", headers=desk, json={"body": "اتكلمت مع العميل"})
        ).status_code == 201
        moved = await client.post(f"/api/v1/leads/{lead_id}/status", headers=desk, json={"status": "contacted"})
        assert moved.status_code == 200, moved.text
        assert moved.json()["status"] == "contacted"
        assert (await client.get(f"/api/v1/leads/{lead_id}/activities", headers=desk)).status_code == 200


async def test_the_new_holder_does_not_gain_the_rest_of_the_pipeline(client, ids: dict[str, dict[str, str]]) -> None:
    """`leads.view_assigned` is a hand-over, not a book: everything else stays 404."""
    async with login(client, MANAGER) as auth:
        await client.post(f"/api/v1/leads/{ids['leads']['ألف']}/assign", headers=auth, json={"assigned_to": ids["users"]["am"]})

    async with login(client, AM) as desk:
        assert (await client.get(f"/api/v1/leads/{ids['leads']['باء']}", headers=desk)).status_code == 404
        assert (await client.get(f"/api/v1/leads/{ids['leads']['باء']}/activities", headers=desk)).status_code == 404
        # a filter that names somebody else cannot widen what the scope already answered
        sneaky = (await client.get(f"/api/v1/leads?assigned_to={ids['users']['rep_b']}", headers=desk)).json()
        assert sneaky["total"] == 0
        # and the sales board is not a screen this desk can open
        assert (await client.get("/api/v1/sales/team", headers=desk)).status_code == 403


async def test_every_internal_seat_is_a_legal_target(client, ids: dict[str, dict[str, str]]) -> None:
    """Manager, admin, customer service, and the other rep — one at a time, each one verified from that seat."""
    lead_id = ids["leads"]["ألف"]
    for email, user_id in (
        (AM, ids["users"]["am"]),
        (ADMIN, ids["users"]["admin"]),
        (MANAGER, ids["users"]["manager"]),
        (REP_B, ids["users"]["rep_b"]),
    ):
        async with login(client, MANAGER) as auth:
            response = await client.post(f"/api/v1/leads/{lead_id}/assign", headers=auth, json={"assigned_to": user_id})
            assert response.status_code == 200, (email, response.text)
            assert response.json()["assignee_id"] == user_id
        async with login(client, email) as holder:
            assert (await client.get(f"/api/v1/leads/{lead_id}", headers=holder)).status_code == 200, (
                f"{email} cannot see the lead it holds"
            )


async def test_a_customer_service_seat_cannot_be_given_a_lead(client, ids: dict[str, dict[str, str]]) -> None:
    """The office's rule: the service desk works the inbox, not the pipeline («أي حد غير خدمة العملاء»)."""
    async with login(client, MANAGER) as auth:
        response = await client.post(f"/api/v1/leads/{ids['leads']['ألف']}/assign", headers=auth, json={"assigned_to": ids["users"]["cs"]})
        assert response.status_code == 422, response.text
        assert response.json()["details"][0]["type"] == "non_assignable_role"
        assert (await _lead(client, auth, ids["leads"]["ألف"]))["assignee_id"] == ids["users"]["rep_a"], "a refused target moved the lead"


async def test_a_portal_account_cannot_be_given_a_lead(client, ids: dict[str, dict[str, str]]) -> None:
    """A portal login is a client. A lead carries internal notes about other clients."""
    async with login(client, MANAGER) as auth:
        response = await client.post(
            f"/api/v1/leads/{ids['leads']['ألف']}/assign", headers=auth, json={"assigned_to": ids["users"]["owner"]}
        )
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "validation_failed"
        assert response.json()["details"][0]["type"] == "portal_target"
        assert (await _lead(client, auth, ids["leads"]["ألف"]))["assignee_id"] == ids["users"]["rep_a"], "a refused target moved the lead"


async def test_a_suspended_seat_cannot_be_given_a_lead(client, ids: dict[str, dict[str, str]]) -> None:
    async with login(client, ADMIN) as auth:
        off = await client.patch(f"/api/v1/users/{ids['users']['am']}", headers=auth, json={"is_active": False})
        assert off.status_code == 200, off.text
    async with login(client, MANAGER) as auth:
        response = await client.post(f"/api/v1/leads/{ids['leads']['ألف']}/assign", headers=auth, json={"assigned_to": ids["users"]["am"]})
        assert response.status_code == 422, response.text
        assert response.json()["details"][0]["type"] == "inactive_target"
        assert (await _lead(client, auth, ids["leads"]["ألف"]))["assignee_id"] == ids["users"]["rep_a"]


async def test_an_unknown_user_is_refused_by_name(client, ids: dict[str, dict[str, str]]) -> None:
    async with login(client, MANAGER) as auth:
        response = await client.post(f"/api/v1/leads/{ids['leads']['ألف']}/assign", headers=auth, json={"assigned_to": str(uuid4())})
        assert response.status_code == 422, response.text
        assert response.json()["details"][0]["field"] == "assigned_to"


async def test_a_lead_created_onto_an_unreachable_seat_is_refused(client, ids: dict[str, dict[str, str]]) -> None:
    """`POST /leads` took any `assigned_to` uuid the form sent, with existence as its only check."""
    async with login(client, MANAGER) as auth:
        response = await client.post(
            "/api/v1/leads",
            headers=auth,
            json={"name": "ليد على بوابة عميل", "assigned_to": ids["users"]["owner"]},
        )
        assert response.status_code == 422, response.text
        assert response.json()["details"][0]["type"] == "portal_target"


async def test_bulk_assignment_splits_across_desks(client, ids: dict[str, dict[str, str]]) -> None:
    """One dialog, two kinds of seat: the rep and the service desk each end up holding one and seeing it."""
    async with get_sessionmaker()() as session:
        rows = [
            Lead(name=f"توزيع {n}", type=ClientType.COMPANY, status=LeadStatus.NEW, mobile=f"+201077{n:06d}", assigned_to=None)
            for n in range(2)
        ]
        session.add_all(rows)
        await session.commit()
        pool_ids = [str(row.id) for row in rows]

    async with login(client, MANAGER) as auth:
        result = await client.post(
            "/api/v1/leads/assign-bulk",
            headers=auth,
            json={"lead_ids": pool_ids, "to": [ids["users"]["rep_b"], ids["users"]["am"]]},
        )
        assert result.status_code == 200, result.text
        assert result.json()["assigned"] == 2
        assert set(result.json()["per_rep"]) == {ids["users"]["rep_b"], ids["users"]["am"]}

    async with login(client, AM) as desk:
        held = (await client.get("/api/v1/leads?page_size=100", headers=desk)).json()
        assert held["total"] == 1
        assert held["items"][0]["assignee_id"] == ids["users"]["am"]


async def test_the_picker_lists_every_seat_that_can_hold_a_lead(client, ids: dict[str, dict[str, str]]) -> None:
    """`GET /leads/assignees` is what the dashboard's picker reads — every active internal seat, no client."""
    async with login(client, MANAGER) as auth:
        rows = (await client.get("/api/v1/leads/assignees", headers=auth)).json()
    offered = {row["user_id"]: row for row in rows}
    for key in ("admin", "manager", "rep_a", "rep_b", "am"):
        assert ids["users"][key] in offered, f"{key} is missing from the picker"
    assert ids["users"]["owner"] not in offered, "a portal login is not a seat a lead can be handed to"
    assert ids["users"]["cs"] not in offered, "customer service is not offered (the office's rule)"
    assert all(row["accepts_leads"] for row in rows)
    assert all(row["role"] for row in rows)
    assert [row["full_name"] for row in rows] == sorted(row["full_name"] for row in rows)
    assert all(isinstance(row["open_leads"], int) for row in rows)


async def test_the_picker_is_manager_only(client, ids: dict[str, dict[str, str]]) -> None:
    """`GET /leads/assignees` hands out the staff roster, so only the seats that may assign may read it.

    Asserted per seat rather than on the one obvious case: the endpoint is new, and the population allowed
    to call it is the whole point of it. `leads.assign` is the gate — a rep does not hold it, and a seat
    that only *receives* leads (account management) does not either, even though it can read the leads it
    was handed.
    """
    allowed = {"manager@brokerhub.test": 200, "admin@brokerhub.test": 200}
    refused = {"rep_a@brokerhub.test": 403, "am@brokerhub.test": 403, "cs@brokerhub.test": 403, "owner@brokerhub.test": 403}
    for email, status in {**allowed, **refused}.items():
        async with login(client, email) as headers:
            response = await client.get("/api/v1/leads/assignees", headers=headers)
            assert response.status_code == status, f"{email}: {response.status_code} {response.text[:120]}"
            if status == 403:
                assert response.json()["details"]["missing"] == ["leads.assign"]


async def test_a_rep_still_cannot_assign(client, ids: dict[str, dict[str, str]]) -> None:
    async with login(client, REP_A) as rep:
        single = await client.post(f"/api/v1/leads/{ids['leads']['ألف']}/assign", headers=rep, json={"assigned_to": ids["users"]["rep_b"]})
        assert single.status_code == 403, single.text
        bulk = await client.post(
            "/api/v1/leads/assign-bulk", headers=rep, json={"lead_ids": [ids["leads"]["ألف"]], "to": [ids["users"]["rep_b"]]}
        )
        assert bulk.status_code == 403, bulk.text


async def test_the_assignment_activity_is_written_once_per_move(client, ids: dict[str, dict[str, str]]) -> None:
    """The audit trail is the office's answer to "who moved this?" — one row per move, not per call site."""
    lead_id = ids["leads"]["ألف"]
    async with login(client, MANAGER) as auth:
        await client.post(f"/api/v1/leads/{lead_id}/assign", headers=auth, json={"assigned_to": ids["users"]["am"], "reason": "تجديد"})
        await client.post(f"/api/v1/leads/{lead_id}/assign", headers=auth, json={"assigned_to": ids["users"]["rep_a"]})
    async with get_sessionmaker()() as session:
        rows = (
            (
                await session.execute(
                    select(LeadActivity).where(LeadActivity.lead_id == UUID(lead_id), LeadActivity.type == ActivityType.ASSIGNMENT)
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 2
    assert any(row.body.endswith("· تجديد") for row in rows), "the reason the manager typed was dropped"
