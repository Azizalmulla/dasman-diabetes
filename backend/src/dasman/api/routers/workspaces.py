from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.api.deps import get_current_user
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import (
    can_create_workspace,
    ensure_can_manage_workspace,
    ensure_can_read_workspace,
    is_admin,
)
from dasman.db.models.enums import WorkspaceMemberRole, WorkspaceStatus
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace, WorkspaceMember
from dasman.db.session import get_db_session
from dasman.schemas.workspace import (
    WorkspaceCreateRequest,
    WorkspaceListResponse,
    WorkspaceOut,
    WorkspaceResponse,
    WorkspaceUpdateRequest,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _workspace_out(workspace: Workspace) -> WorkspaceOut:
    return WorkspaceOut(
        id=workspace.id,
        organization_id=workspace.organization_id,
        owner_id=workspace.owner_id,
        name=workspace.name,
        type=workspace.type.value,
        status=workspace.status.value,
        visibility=workspace.visibility.value,
        settings_json=workspace.settings_json,
        created_at=workspace.created_at,
    )


async def _get_workspace_or_404(db: AsyncSession, workspace_id: UUID) -> Workspace:
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return workspace


@router.get("", response_model=WorkspaceListResponse)
async def list_workspaces(
    include_archived: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> WorkspaceListResponse:
    if current_user.organization_id is None:
        return WorkspaceListResponse(workspaces=[])

    query = select(Workspace)
    if is_admin(current_user):
        query = query.where(Workspace.organization_id == current_user.organization_id)
    else:
        membership_exists = exists().where(
            WorkspaceMember.workspace_id == Workspace.id,
            WorkspaceMember.user_id == current_user.id,
        )
        query = query.where(or_(Workspace.owner_id == current_user.id, membership_exists))

    if not include_archived:
        query = query.where(Workspace.status == WorkspaceStatus.ACTIVE)

    result = await db.execute(query.order_by(Workspace.created_at.desc()))
    return WorkspaceListResponse(workspaces=[_workspace_out(workspace) for workspace in result.scalars()])


@router.post("", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace(
    payload: WorkspaceCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> WorkspaceResponse:
    if not can_create_workspace(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")

    if current_user.organization_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="User has no organization")

    workspace = Workspace(
        organization_id=current_user.organization_id,
        owner_id=current_user.id,
        name=payload.name.strip(),
        type=payload.type,
        visibility=payload.visibility,
        settings_json=payload.settings_json,
    )
    db.add(workspace)
    await db.flush()
    db.add(
        WorkspaceMember(
            workspace_id=workspace.id,
            user_id=current_user.id,
            role=WorkspaceMemberRole.OWNER,
        )
    )
    await write_audit_log(
        db,
        action="workspace.create",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="workspace",
        entity_id=workspace.id,
        metadata={"name": workspace.name, "type": workspace.type.value},
        request=request,
    )
    await db.commit()
    await db.refresh(workspace)
    return WorkspaceResponse(workspace=_workspace_out(workspace))


@router.get("/{workspace_id}", response_model=WorkspaceResponse)
async def get_workspace(
    workspace_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> WorkspaceResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    return WorkspaceResponse(workspace=_workspace_out(workspace))


@router.patch("/{workspace_id}", response_model=WorkspaceResponse)
async def update_workspace(
    workspace_id: UUID,
    payload: WorkspaceUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> WorkspaceResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)

    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        if field == "name" and isinstance(value, str):
            value = value.strip()
        setattr(workspace, field, value)

    await write_audit_log(
        db,
        action="workspace.archive" if workspace.status == WorkspaceStatus.ARCHIVED else "workspace.update",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="workspace",
        entity_id=workspace.id,
        metadata={"updated_fields": sorted(update_data.keys())},
        request=request,
    )
    await db.commit()
    await db.refresh(workspace)
    return WorkspaceResponse(workspace=_workspace_out(workspace))


@router.delete("/{workspace_id}")
async def archive_workspace(
    workspace_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)

    workspace.status = WorkspaceStatus.ARCHIVED
    await write_audit_log(
        db,
        action="workspace.archive",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="workspace",
        entity_id=workspace.id,
        metadata={},
        request=request,
    )
    await db.commit()
    return {"status": "archived"}
