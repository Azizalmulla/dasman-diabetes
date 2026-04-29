from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.core.rbac import user_role_names
from dasman.db.models.enums import WorkspaceMemberRole
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace, WorkspaceMember

MANAGE_WORKSPACE_ROLES = {"Admin", "Researcher", "Clinician"}
CREATE_WORKSPACE_ROLES = {"Admin", "Researcher", "Clinician"}

# Phase 1B visibility semantics:
# - private: owner, explicit members, and organization Admins only.
# - organization: stored/displayed metadata only for now; it does not grant org-wide access yet.
# - Org-wide access can be implemented later if explicitly approved.


def is_admin(user: User) -> bool:
    return "Admin" in user_role_names(user)


def can_create_workspace(user: User) -> bool:
    return bool(user_role_names(user).intersection(CREATE_WORKSPACE_ROLES))


async def get_workspace_membership_role(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    user_id: UUID,
) -> WorkspaceMemberRole | None:
    result = await db.execute(
        select(WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
        )
    )
    return result.scalar_one_or_none()


async def can_read_workspace(db: AsyncSession, *, user: User, workspace: Workspace) -> bool:
    if is_admin(user) and workspace.organization_id == user.organization_id:
        return True

    if workspace.owner_id == user.id:
        return True

    membership_role = await get_workspace_membership_role(
        db,
        workspace_id=workspace.id,
        user_id=user.id,
    )
    return membership_role is not None


async def can_manage_workspace(db: AsyncSession, *, user: User, workspace: Workspace) -> bool:
    roles = user_role_names(user)
    if not roles.intersection(MANAGE_WORKSPACE_ROLES):
        return False

    if is_admin(user) and workspace.organization_id == user.organization_id:
        return True

    if workspace.owner_id == user.id:
        return True

    membership_role = await get_workspace_membership_role(
        db,
        workspace_id=workspace.id,
        user_id=user.id,
    )
    return membership_role in {WorkspaceMemberRole.OWNER, WorkspaceMemberRole.EDITOR}


async def ensure_can_read_workspace(db: AsyncSession, *, user: User, workspace: Workspace) -> None:
    if not await can_read_workspace(db, user=user, workspace=workspace):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")


async def ensure_can_manage_workspace(
    db: AsyncSession, *, user: User, workspace: Workspace
) -> None:
    if not await can_manage_workspace(db, user=user, workspace=workspace):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions"
        )
