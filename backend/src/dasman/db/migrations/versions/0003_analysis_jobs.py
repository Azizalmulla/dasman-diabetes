"""add analysis jobs

Revision ID: 0003_analysis_jobs
Revises: 0002_seed_roles
Create Date: 2026-04-29
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003_analysis_jobs"
down_revision: str | None = "0002_seed_roles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analysis_jobs",
        sa.Column("dataset_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("analysis_type", sa.String(length=64), nullable=False),
        sa.Column(
            "selected_variables_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("result_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("chart_files_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_analysis_jobs_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["datasets.id"],
            name=op.f("fk_analysis_jobs_dataset_id_datasets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_analysis_jobs_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analysis_jobs")),
    )
    op.create_index(
        "ix_analysis_jobs_dataset_created",
        "analysis_jobs",
        ["dataset_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_analysis_jobs_workspace_created",
        "analysis_jobs",
        ["workspace_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_analysis_jobs_created_by"), "analysis_jobs", ["created_by"], unique=False
    )
    op.create_index(
        op.f("ix_analysis_jobs_dataset_id"), "analysis_jobs", ["dataset_id"], unique=False
    )
    op.create_index(
        op.f("ix_analysis_jobs_workspace_id"), "analysis_jobs", ["workspace_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_analysis_jobs_workspace_id"), table_name="analysis_jobs")
    op.drop_index(op.f("ix_analysis_jobs_dataset_id"), table_name="analysis_jobs")
    op.drop_index(op.f("ix_analysis_jobs_created_by"), table_name="analysis_jobs")
    op.drop_index("ix_analysis_jobs_workspace_created", table_name="analysis_jobs")
    op.drop_index("ix_analysis_jobs_dataset_created", table_name="analysis_jobs")
    op.drop_table("analysis_jobs")
