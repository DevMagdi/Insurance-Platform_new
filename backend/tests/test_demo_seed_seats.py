"""The demo seed's *own* seats, driven end to end.

Why this test exists: the account-manager seat's lead flow was reported fixed while it was not. The tests that
covered it used the fixture seats `conftest.bootstrap` creates — a `am@brokerhub.test` whose role, permissions
and scope were assembled by the fixture — so they proved the API rule and nothing about what the demo actually
ships. This one runs `scripts/seed_demo.py` into a database of its own and signs in with the seat the seed
creates, which is the seat a client opens.

It uses a fresh engine rather than the shared fixture because the seed owns its masters (insurers, insurance
types, SLA policies): the fixture's bootstrap creates only what the tests need, and a seed that "top up"s into
it has nothing to attach a lead or a request to.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

BACKEND = Path(__file__).resolve().parents[1]
DEMO_PASSWORD = "Demo-Pass-2026"


def _seed_module() -> Any:
    """`scripts/` is not a package: load the seed by path so the test drives the file the deploy runs."""
    path = BACKEND / "scripts" / "seed_demo.py"
    spec = importlib.util.spec_from_file_location("seed_demo_under_test", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest_asyncio.fixture
async def demo_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    from app.core.db import set_engine, set_sessionmaker
    from app.main import create_app
    from app.models.base import Base

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'demo.db'}", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    set_engine(engine)
    set_sessionmaker(maker)

    monkeypatch.setenv("SEED_PASSWORD", DEMO_PASSWORD)
    await _seed_module().seed_demo()

    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
        yield client

    await engine.dispose()
    set_sessionmaker(None)
    set_engine(None)


async def _token(client: AsyncClient, email: str) -> dict[str, str]:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": DEMO_PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _board(client: AsyncClient, headers: dict[str, str]) -> list[dict[str, object]]:
    response = await client.get("/api/v1/leads/board", headers=headers)
    assert response.status_code == 200, response.text
    return [item for column in response.json()["columns"] for item in column["items"]]


async def test_the_seeded_account_manager_opens_and_works_the_lead_it_holds(demo_client: AsyncClient) -> None:
    headers = await _token(demo_client, "am@brokerhub.test")
    board = await _board(demo_client, headers)
    assert board, "the seat the seed hands a lead to must see that lead on its own board"

    lead_id = str(board[0]["id"])
    detail = await demo_client.get(f"/api/v1/leads/{lead_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["assignee_name"], "the lead it can read must name its owner"

    # reading it is not the same as working it: a note is what a non-sales seat actually does with a lead
    note = await demo_client.post(
        f"/api/v1/leads/{lead_id}/activities", headers=headers, json={"body": "كلّمنا العميل وحجزنا اجتماع تجديد."}
    )
    assert note.status_code == 201, note.text

    # and the lead is not the whole book: the seed's rep leads stay invisible to this seat
    rep_headers = await _token(demo_client, "rep@brokerhub.test")
    rep_leads = await _board(demo_client, rep_headers)
    rep_lead_ids = {str(item["id"]) for item in rep_leads}
    assert rep_lead_ids, "the rep seat has its own leads"
    assert rep_lead_ids.isdisjoint({str(item["id"]) for item in board}), "the two seats must not share a book"


async def test_the_seeded_customer_service_seat_holds_no_lead(demo_client: AsyncClient) -> None:
    """The office's rule: assignment goes to anyone *except* customer service, and that seat cannot read one."""
    headers = await _token(demo_client, "cs@brokerhub.test")
    response = await demo_client.get("/api/v1/leads", headers=headers)
    assert response.status_code == 403, response.text


async def test_the_seeded_book_looks_like_an_office_and_not_like_a_fixture(demo_client: AsyncClient) -> None:
    """Ten leads across the columns, four requests, and the word «ديمو» nowhere a client would read it."""
    headers = await _token(demo_client, "admin@brokerhub.test")
    board = await _board(demo_client, headers)
    assert len(board) >= 10
    assert not any("ديمو" in str(item["name"]) for item in board)

    requests = await demo_client.get("/api/v1/requests?page_size=50", headers=headers)
    assert requests.status_code == 200, requests.text
    rows = requests.json()["items"]
    assert len(rows) >= 4
    assert any(row["is_overdue"] for row in rows), "the overdue state must be visible on the demo's inbox"
    assert any(not row["is_overdue"] for row in rows)
