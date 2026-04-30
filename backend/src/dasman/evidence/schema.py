from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Literal

SourceType = Literal[
    "pubmed",
    "semantic_scholar",
    "clinical_trials",
    "open_targets",
    "monarch",
    "mgi",
    "imaging_dataset_registry",
    "bioimage_archive",
    "idr",
]
EvidenceTier = Literal[
    "human_evidence",
    "animal_model_evidence",
    "in_vitro_cell_evidence",
    "mechanism_evidence",
    "imaging_dataset_evidence",
    "speculative_testable_hypothesis",
]
SpeciesContext = Literal["human", "mouse", "rat", "cell", "mixed", "unknown"]
ImagingSourceType = Literal[
    "retinal_dataset",
    "oct_dataset",
    "microscopy_dataset",
    "histology_dataset",
    "animal_imaging_dataset",
    "biological_imaging_dataset",
]


@dataclass(frozen=True)
class ExternalEvidenceItem:
    source_type: SourceType
    source_name: str
    title: str
    abstract_or_summary: str | None = None
    authors: list[str] = field(default_factory=list)
    year_or_date: str | None = None
    url: str | None = None
    external_id: str | None = None
    doi: str | None = None
    journal_or_venue: str | None = None
    trial_status: str | None = None
    conditions: list[str] = field(default_factory=list)
    interventions: list[str] = field(default_factory=list)
    relevance_reason: str | None = None
    evidence_tier: EvidenceTier = "mechanism_evidence"
    species_context: SpeciesContext = "unknown"
    translation_limitation: str | None = None
    imaging_source_type: ImagingSourceType | None = None
    dataset_reuse_opportunity: str | None = None
    access_notes: str | None = None
    license_notes: str | None = None
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict:
        data = asdict(self)
        data["retrieved_at"] = self.retrieved_at.isoformat()
        data["source_id"] = self.source_key
        return data

    @property
    def source_key(self) -> str:
        return f"{self.source_type}:{self.external_id or self.title}"


@dataclass(frozen=True)
class EvidenceToolResult:
    tool_name: str
    source_type: SourceType
    query: str
    max_results: int
    items: list[ExternalEvidenceItem] = field(default_factory=list)
    error: str | None = None
    latency_ms: int | None = None

    @property
    def succeeded(self) -> bool:
        return self.error is None

    def to_output_json(self) -> dict:
        return {
            "source_type": self.source_type,
            "source_name": self.tool_name,
            "query": self.query,
            "max_results": self.max_results,
            "items": [item.to_dict() for item in self.items],
            "result_count": len(self.items),
            "error": self.error,
            "latency_ms": self.latency_ms,
        }
