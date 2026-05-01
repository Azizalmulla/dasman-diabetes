from __future__ import annotations

import uuid

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from dasman.db.base import Base
from dasman.db.models.enums import (
    ChatThreadStatus,
    DatasetStatus,
    FileKind,
    HypothesisStatus,
    MessageRole,
    ReportKind,
    ReportStatus,
    enum_values,
)
from dasman.db.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ChatThread(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "chat_threads"
    __table_args__ = (
        Index("ix_chat_threads_workspace_updated", "workspace_id", "updated_at"),
        Index("ix_chat_threads_workspace_status", "workspace_id", "status"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(
        String(255), nullable=False, default="Untitled research chat"
    )
    status: Mapped[ChatThreadStatus] = mapped_column(
        Enum(ChatThreadStatus, values_callable=enum_values, native_enum=False),
        nullable=False,
        default=ChatThreadStatus.ACTIVE,
        server_default=ChatThreadStatus.ACTIVE.value,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class Message(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_workspace_created", "workspace_id", "created_at"),
        Index("ix_messages_thread_created", "chat_thread_id", "created_at"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    chat_thread_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("chat_threads.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    role: Mapped[MessageRole] = mapped_column(
        Enum(MessageRole, values_callable=enum_values, native_enum=False),
        nullable=False,
    )
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )


class File(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "files"
    __table_args__ = (Index("ix_files_workspace_kind", "workspace_id", "kind"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    kind: Mapped[FileKind] = mapped_column(
        Enum(FileKind, values_callable=enum_values, native_enum=False),
        nullable=False,
    )
    storage_uri: Mapped[str] = mapped_column(Text, nullable=False)
    mime: Mapped[str] = mapped_column(String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)


class Dataset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "datasets"

    file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    schema_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    profile_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[DatasetStatus] = mapped_column(
        Enum(DatasetStatus, values_callable=enum_values, native_enum=False),
        nullable=False,
        default=DatasetStatus.UPLOADED,
        server_default=DatasetStatus.UPLOADED.value,
    )


class AnalysisJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "analysis_jobs"
    __table_args__ = (
        Index("ix_analysis_jobs_dataset_created", "dataset_id", "created_at"),
        Index("ix_analysis_jobs_workspace_created", "workspace_id", "created_at"),
    )

    dataset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("datasets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    analysis_type: Mapped[str] = mapped_column(String(64), nullable=False)
    selected_variables_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    result_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    chart_files_json: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Image(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "images"

    file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    modality: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class Hypothesis(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hypotheses"
    __table_args__ = (Index("ix_hypotheses_workspace_status", "workspace_id", "status"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    scores_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    evidence_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    confounders_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    next_experiment_md: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[HypothesisStatus] = mapped_column(
        Enum(HypothesisStatus, values_callable=enum_values, native_enum=False),
        nullable=False,
        default=HypothesisStatus.DRAFT,
        server_default=HypothesisStatus.DRAFT.value,
    )


class LiteratureResult(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "literature_results"
    __table_args__ = (Index("ix_literature_results_workspace_source", "workspace_id", "source"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    items_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class Report(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "reports"
    __table_args__ = (Index("ix_reports_workspace_kind", "workspace_id", "kind"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[ReportKind] = mapped_column(
        Enum(ReportKind, values_callable=enum_values, native_enum=False),
        nullable=False,
    )
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    pdf_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[ReportStatus] = mapped_column(
        Enum(ReportStatus, values_callable=enum_values, native_enum=False),
        nullable=False,
        default=ReportStatus.DRAFT,
        server_default=ReportStatus.DRAFT.value,
    )
