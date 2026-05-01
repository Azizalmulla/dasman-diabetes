"""workspace chat threads

Revision ID: 0006_chat_threads
Revises: 0005_short_workflow_ids
Create Date: 2026-05-01
"""

from collections.abc import Sequence
from uuid import uuid4

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0006_chat_threads"
down_revision: str | None = "0005_short_workflow_ids"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chat_threads",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "title",
            sa.String(length=255),
            nullable=False,
            server_default="Untitled research chat",
        ),
        sa.Column(
            "status",
            sa.Enum("active", "archived", native_enum=False),
            nullable=False,
            server_default="active",
        ),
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
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_chat_threads_workspace_id", "chat_threads", ["workspace_id"])
    op.create_index("ix_chat_threads_created_by_user_id", "chat_threads", ["created_by_user_id"])
    op.create_index(
        "ix_chat_threads_workspace_updated", "chat_threads", ["workspace_id", "updated_at"]
    )
    op.create_index(
        "ix_chat_threads_workspace_status", "chat_threads", ["workspace_id", "status"]
    )

    op.add_column(
        "messages",
        sa.Column("chat_thread_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "agent_runs",
        sa.Column("chat_thread_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_messages_chat_thread_id_chat_threads",
        "messages",
        "chat_threads",
        ["chat_thread_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_agent_runs_chat_thread_id_chat_threads",
        "agent_runs",
        "chat_threads",
        ["chat_thread_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_messages_chat_thread_id", "messages", ["chat_thread_id"])
    op.create_index("ix_messages_thread_created", "messages", ["chat_thread_id", "created_at"])
    op.create_index("ix_agent_runs_chat_thread_id", "agent_runs", ["chat_thread_id"])

    _create_default_threads_for_existing_workspaces()


def downgrade() -> None:
    op.drop_index("ix_agent_runs_chat_thread_id", table_name="agent_runs")
    op.drop_index("ix_messages_thread_created", table_name="messages")
    op.drop_index("ix_messages_chat_thread_id", table_name="messages")
    op.drop_constraint("fk_agent_runs_chat_thread_id_chat_threads", "agent_runs", type_="foreignkey")
    op.drop_constraint("fk_messages_chat_thread_id_chat_threads", "messages", type_="foreignkey")
    op.drop_column("agent_runs", "chat_thread_id")
    op.drop_column("messages", "chat_thread_id")
    op.drop_index("ix_chat_threads_workspace_status", table_name="chat_threads")
    op.drop_index("ix_chat_threads_workspace_updated", table_name="chat_threads")
    op.drop_index("ix_chat_threads_created_by_user_id", table_name="chat_threads")
    op.drop_index("ix_chat_threads_workspace_id", table_name="chat_threads")
    op.drop_table("chat_threads")


def _create_default_threads_for_existing_workspaces() -> None:
    connection = op.get_bind()
    workspaces = connection.exec_driver_sql("SELECT id, owner_id FROM workspaces").fetchall()
    for workspace_id, owner_id in workspaces:
        thread_id = uuid4()
        connection.execute(
            sa.text(
                """
                INSERT INTO chat_threads (
                    id, workspace_id, created_by_user_id, title, status, created_at, updated_at
                )
                VALUES (
                    :id, :workspace_id, :created_by_user_id, 'Default research chat', 'active',
                    COALESCE(
                        (SELECT MIN(created_at) FROM messages WHERE workspace_id = :workspace_id),
                        now()
                    ),
                    COALESCE(
                        (SELECT MAX(created_at) FROM messages WHERE workspace_id = :workspace_id),
                        now()
                    )
                )
                """
            ),
            {
                "id": thread_id,
                "workspace_id": workspace_id,
                "created_by_user_id": owner_id,
            },
        )
        connection.execute(
            sa.text("UPDATE messages SET chat_thread_id = :thread_id WHERE workspace_id = :workspace_id"),
            {"thread_id": thread_id, "workspace_id": workspace_id},
        )
        connection.execute(
            sa.text(
                "UPDATE agent_runs SET chat_thread_id = :thread_id WHERE workspace_id = :workspace_id"
            ),
            {"thread_id": thread_id, "workspace_id": workspace_id},
        )
