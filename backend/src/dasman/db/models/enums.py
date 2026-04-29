from enum import StrEnum


def enum_values(enum_cls: type[StrEnum]) -> list[str]:
    return [member.value for member in enum_cls]


class UserStatus(StrEnum):
    ACTIVE = "active"
    INVITED = "invited"
    DISABLED = "disabled"


class WorkspaceType(StrEnum):
    RESEARCH = "research"
    LITERATURE = "literature"
    DATASET = "dataset"
    IMAGING = "imaging"
    REPORT = "report"


class WorkspaceStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class WorkspaceVisibility(StrEnum):
    PRIVATE = "private"
    ORGANIZATION = "organization"


class WorkspaceMemberRole(StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    AGENT = "agent"
    TOOL = "tool"


class FileKind(StrEnum):
    RESEARCH_FILE = "research_file"
    DATASET = "dataset"
    IMAGE = "image"
    REPORT_ASSET = "report_asset"
    OTHER = "other"


class DatasetStatus(StrEnum):
    UPLOADED = "uploaded"
    PROFILING = "profiling"
    PROFILED = "profiled"
    FAILED = "failed"


class AgentRunMode(StrEnum):
    DISCOVERY_LAB = "discovery_lab"
    HYPOTHESIS_EXPLORER = "hypothesis_explorer"
    LITERATURE_INTELLIGENCE = "literature_intelligence"
    NOVELTY_RADAR = "novelty_radar"
    DATASET_EXPLORER = "dataset_explorer"
    IMAGING_ASSISTANT = "imaging_assistant"
    PDF_INTELLIGENCE = "pdf_intelligence"
    COMBINED_ATTACHMENT_INTELLIGENCE = "combined_attachment_intelligence"
    EXPERIMENT_DESIGNER = "experiment_designer"
    REPORT_BUILDER = "report_builder"


class CreativityLevel(StrEnum):
    CONSERVATIVE = "conservative"
    BALANCED = "balanced"
    WILD = "wild"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StepStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class HypothesisStatus(StrEnum):
    DRAFT = "draft"
    SAVED = "saved"
    REJECTED = "rejected"
    ARCHIVED = "archived"


class ReportStatus(StrEnum):
    DRAFT = "draft"
    GENERATING = "generating"
    READY = "ready"
    FAILED = "failed"


class ReportKind(StrEnum):
    PROPOSAL = "proposal"
    LITERATURE_REVIEW = "literature_review"
    STUDY_DESIGN = "study_design"
    ANALYSIS_SUMMARY = "analysis_summary"
    ABSTRACT = "abstract"
    EXECUTIVE_SUMMARY = "executive_summary"
