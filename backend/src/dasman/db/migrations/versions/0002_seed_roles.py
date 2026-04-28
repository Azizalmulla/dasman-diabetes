"""seed roles

Revision ID: 0002_seed_roles
Revises: 0001_initial_schema
Create Date: 2026-04-28
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0002_seed_roles"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


ROLE_IDS = {
    "Admin": "00000000-0000-4000-8000-000000000001",
    "Researcher": "00000000-0000-4000-8000-000000000002",
    "Clinician": "00000000-0000-4000-8000-000000000003",
    "Viewer": "00000000-0000-4000-8000-000000000004",
}


def upgrade() -> None:
    bind = op.get_bind()
    for name, role_id in ROLE_IDS.items():
        bind.execute(
            sa.text(
                """
            INSERT INTO roles (id, name, description, created_at)
            VALUES (:id, :name, :description, now())
            ON CONFLICT (name) DO NOTHING
            """
            ),
            {
                "id": role_id,
                "name": name,
                "description": f"{name} role",
            },
        )


def downgrade() -> None:
    op.execute("DELETE FROM roles WHERE name IN ('Admin', 'Researcher', 'Clinician', 'Viewer')")
