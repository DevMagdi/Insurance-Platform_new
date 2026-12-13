"""Lead assignment to any internal seat: the `leads.view_assigned` permission.

The application matrix (`app/domain/permissions.py`) is what a fresh install seeds, but a database that is
already deployed never re-runs `app.seed` — so a permission added to the matrix would exist in the code and
not in the `permissions` table, and the roles that need it would keep answering 403. This revision carries
the same two facts as data: the slug itself, and the grant to the two desks a lead may now be handed to.

Granted to `customer_service` and `account_manager` only. It is deliberately narrow: the permission reads
*the leads assigned to me*, nothing else, so a seat that receives one hand-over does not join the sales book.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "0012_lead_assignment_any_seat"
down_revision: str | None = "0011_score8_finance_controls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CODE = "leads.view_assigned"
GRANTED_TO = ("customer_service", "account_manager")

_permissions = sa.table(
    "permissions",
    sa.column("id", sa.Uuid()),
    sa.column("code", sa.String(64)),
    sa.column("description", sa.Text()),
    sa.column("group", sa.String(40)),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)
_roles = sa.table("roles", sa.column("id", sa.Uuid()), sa.column("code", sa.String(48)))
_role_permissions = sa.table(
    "role_permissions",
    sa.column("role_id", sa.Uuid()),
    sa.column("permission_id", sa.Uuid()),
)


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)
    permission_id = bind.execute(sa.select(_permissions.c.id).where(_permissions.c.code == CODE)).scalar_one_or_none()
    if permission_id is None:
        permission_id = uuid4()
        bind.execute(
            _permissions.insert().values(
                id=permission_id,
                code=CODE,
                description="يرى الليدات المسندة إليه فقط (خدمة العملاء ومدير الحساب) — allows holding a handed-over lead",
                group="leads",
                created_at=now,
                updated_at=now,
            )
        )
    role_ids = bind.execute(sa.select(_roles.c.id).where(_roles.c.code.in_(GRANTED_TO))).scalars().all()
    for role_id in role_ids:
        exists = bind.execute(
            sa.select(_role_permissions.c.role_id).where(
                _role_permissions.c.role_id == role_id, _role_permissions.c.permission_id == permission_id
            )
        ).first()
        if exists is None:
            bind.execute(_role_permissions.insert().values(role_id=role_id, permission_id=permission_id))


def downgrade() -> None:
    bind = op.get_bind()
    permission_id = bind.execute(sa.select(_permissions.c.id).where(_permissions.c.code == CODE)).scalar_one_or_none()
    if permission_id is None:
        return
    bind.execute(_role_permissions.delete().where(_role_permissions.c.permission_id == permission_id))
    bind.execute(_permissions.delete().where(_permissions.c.id == permission_id))
