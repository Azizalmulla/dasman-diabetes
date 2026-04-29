"""add workspace research state

Revision ID: 0004_workspace_research_state
Revises: 0003_analysis_jobs
Create Date: 2026-04-29
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0004_workspace_research_state"
down_revision: str | None = "0003_analysis_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workspace_research_state",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("current_research_goal", sa.Text(), nullable=True),
        sa.Column("active_hypotheses_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence_map_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("mechanisms_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("artifacts_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("strongest_direction_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("open_questions_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("next_steps_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_workspace_research_state_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_research_state")),
        sa.UniqueConstraint(
            "workspace_id", name="uq_workspace_research_state_workspace_id"
        ),
    )
    op.create_index(
        op.f("ix_workspace_research_state_workspace_id"),
        "workspace_research_state",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        "ix_workspace_research_state_workspace_updated",
        "workspace_research_state",
        ["workspace_id", "updated_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_workspace_research_state_workspace_updated",
        table_name="workspace_research_state",
    )
    op.drop_index(
        op.f("ix_workspace_research_state_workspace_id"),
        table_name="workspace_research_state",
    )
    op.drop_table("workspace_research_state")
