from __future__ import annotations

import uuid

from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from dasman.db.base import Base
from dasman.db.models.enums import (
    WorkspaceMemberRole,
    WorkspaceStatus,
    WorkspaceType,
    WorkspaceVisibility,
    enum_values,
)
from dasman.db.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class Workspace(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "workspaces"
    __table_args__ = (
        Index("ix_workspaces_org_status", "organization_id", "status"),
        Index("ix_workspaces_owner_status", "owner_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[WorkspaceType] = mapped_column(
        Enum(WorkspaceType, values_callable=enum_values, native_enum=False),
        nullable=False,
        default=WorkspaceType.RESEARCH,
        server_default=WorkspaceType.RESEARCH.value,
    )
    status: Mapped[WorkspaceStatus] = mapped_column(
        Enum(WorkspaceStatus, values_callable=enum_values, native_enum=False),
        nullable=False,
        default=WorkspaceStatus.ACTIVE,
        server_default=WorkspaceStatus.ACTIVE.value,
    )
    visibility: Mapped[WorkspaceVisibility] = mapped_column(
        Enum(WorkspaceVisibility, values_callable=enum_values, native_enum=False),
        nullable=False,
        default=WorkspaceVisibility.PRIVATE,
        server_default=WorkspaceVisibility.PRIVATE.value,
    )
    settings_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    organization: Mapped["Organization"] = relationship(back_populates="workspaces")
    members: Mapped[list["WorkspaceMember"]] = relationship(back_populates="workspace")


class WorkspaceMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "workspace_members"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_workspace_members_pair"),
        Index("ix_workspace_members_workspace_role", "workspace_id", "role"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[WorkspaceMemberRole] = mapped_column(
        Enum(WorkspaceMemberRole, values_callable=enum_values, native_enum=False),
        nullable=False,
        default=WorkspaceMemberRole.VIEWER,
        server_default=WorkspaceMemberRole.VIEWER.value,
    )

    workspace: Mapped["Workspace"] = relationship(back_populates="members")


class WorkspaceResearchState(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "workspace_research_state"
    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_workspace_research_state_workspace_id"),
        Index("ix_workspace_research_state_workspace_updated", "workspace_id", "updated_at"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    current_research_goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    active_hypotheses_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    evidence_map_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    mechanisms_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    artifacts_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    strongest_direction_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    open_questions_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    next_steps_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
