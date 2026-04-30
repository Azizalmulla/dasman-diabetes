from __future__ import annotations

import asyncio
import html
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from dasman.evidence.cache import SimpleTTLCache
from dasman.evidence.schema import EvidenceToolResult, ExternalEvidenceItem, SourceType

HTTPTransportFactory = Callable[[], httpx.AsyncBaseTransport | None]
SEMANTIC_SCHOLAR_MIN_INTERVAL_SECONDS = 1.1
_SEMANTIC_SCHOLAR_RATE_LIMIT_LOCK = asyncio.Lock()
_SEMANTIC_SCHOLAR_LAST_REQUEST_AT = 0.0

OPEN_TARGETS_SEARCH_QUERY = """
query OpenTargetsDiseaseSearch($queryString: String!) {
  search(queryString: $queryString) {
    hits {
      id
      entity
      object {
        ... on Disease {
          id
          name
          description
        }
      }
    }
  }
}
"""

OPEN_TARGETS_DISEASE_TARGETS_QUERY = """
query OpenTargetsDiseaseTargets($efoId: String!, $size: Int!) {
  disease(efoId: $efoId) {
    id
    name
    associatedTargets(page: { index: 0, size: $size }) {
      rows {
        score
        target {
          id
          approvedSymbol
          approvedName
        }
        datatypeScores {
          id
          score
        }
      }
    }
  }
}
"""

IMAGING_DATASET_REGISTRY: list[dict[str, str]] = [
    {
        "name": "EyePACS Diabetic Retinopathy Detection",
        "source_type": "retinal_dataset",
        "summary": (
            "Large public fundus photograph dataset used for diabetic retinopathy grading "
            "research and algorithm development."
        ),
        "url": "https://www.kaggle.com/c/diabetic-retinopathy-detection",
        "species": "human",
        "access_notes": "Available through Kaggle competition/data access workflow.",
        "license_notes": "Reuse is governed by Kaggle competition/data terms; verify permitted use before analysis.",
    },
    {
        "name": "Messidor / Messidor-2",
        "source_type": "retinal_dataset",
        "summary": (
            "Public retinal fundus datasets with diabetic retinopathy grading annotations used "
            "for screening and algorithm validation research."
        ),
        "url": "https://www.adcis.net/en/third-party/messidor/",
        "species": "human",
        "access_notes": "Access details are provided by the Messidor dataset host.",
        "license_notes": "Dataset terms must be verified with the host before reuse.",
    },
    {
        "name": "APTOS 2019 Blindness Detection",
        "source_type": "retinal_dataset",
        "summary": "Kaggle-hosted retinal image dataset for diabetic retinopathy severity research.",
        "url": "https://www.kaggle.com/c/aptos2019-blindness-detection",
        "species": "human",
        "access_notes": "Available through Kaggle competition/data access workflow.",
        "license_notes": "Reuse is governed by Kaggle competition/data terms; verify permitted use before analysis.",
    },
    {
        "name": "IDRiD",
        "source_type": "retinal_dataset",
        "summary": (
            "Indian Diabetic Retinopathy Image Dataset with fundus images and annotations for "
            "retinopathy lesion and disease grading research."
        ),
        "url": "https://idrid.grand-challenge.org/",
        "species": "human",
        "access_notes": "Available through the IDRiD Grand Challenge site.",
        "license_notes": "Reuse terms must be verified through the challenge/dataset host.",
    },
    {
        "name": "DDR Dataset",
        "source_type": "retinal_dataset",
        "summary": "Diabetic retinopathy fundus image dataset for lesion and DR grading research.",
        "url": "https://github.com/nkicsl/DDR-dataset",
        "species": "human",
        "access_notes": "Dataset access information is provided by the DDR dataset maintainers.",
        "license_notes": "Verify current license and access terms before reuse.",
    },
    {
        "name": "Retinal OCT Images (Kermany OCT)",
        "source_type": "oct_dataset",
        "summary": (
            "Retinal OCT dataset commonly used for ophthalmic image classification research, "
            "including diabetic macular edema examples."
        ),
        "url": "https://data.mendeley.com/datasets/rscbjbr9sj/2",
        "species": "human",
        "access_notes": "Available through Mendeley Data.",
        "license_notes": "Verify the current Mendeley Data license and citation requirements before reuse.",
    },
]


class EvidenceToolError(Exception):
    pass


class ExternalEvidenceAdapter:
    tool_name: str
    source_type: SourceType

    async def search(
        self,
        *,
        query: str,
        max_results: int,
        timeout_seconds: float,
    ) -> list[ExternalEvidenceItem]:
        raise NotImplementedError


class BaseHTTPAdapter(ExternalEvidenceAdapter):
    def __init__(
        self,
        *,
        cache: SimpleTTLCache[list[ExternalEvidenceItem]] | None = None,
        transport_factory: HTTPTransportFactory | None = None,
    ) -> None:
        self.cache = cache or SimpleTTLCache()
        self.transport_factory = transport_factory

    def _cache_key(self, query: str, max_results: int) -> str:
        return f"{self.tool_name}:{max_results}:{query.strip().lower()}"

    async def _get_json(
        self,
        url: str,
        *,
        params: dict[str, Any],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        response = await self._request("GET", url, params=params, timeout_seconds=timeout_seconds)
        return response.json()

    async def _get_text(
        self,
        url: str,
        *,
        params: dict[str, Any],
        timeout_seconds: float,
    ) -> str:
        response = await self._request("GET", url, params=params, timeout_seconds=timeout_seconds)
        return response.text

    async def _post_json(
        self,
        url: str,
        *,
        json_payload: dict[str, Any],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        response = await self._request(
            "POST",
            url,
            params={},
            json_payload=json_payload,
            timeout_seconds=timeout_seconds,
        )
        return response.json()

    async def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any],
        json_payload: dict[str, Any] | None = None,
        timeout_seconds: float,
    ) -> httpx.Response:
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                transport = self.transport_factory() if self.transport_factory else None
                async with httpx.AsyncClient(
                    timeout=timeout_seconds, transport=transport
                ) as client:
                    response = await client.request(
                        method,
                        url,
                        params=params,
                        json=json_payload,
                        headers=self._headers(),
                    )
                if response.status_code in {429, 500, 502, 503, 504} and attempt == 0:
                    await asyncio.sleep(0.25)
                    continue
                response.raise_for_status()
                return response
            except (httpx.HTTPError, httpx.TimeoutException) as exc:
                last_error = exc
                if attempt == 0:
                    await asyncio.sleep(0.25)
                    continue
        raise EvidenceToolError(f"{self.tool_name} request failed: {last_error}") from last_error

    def _headers(self) -> dict[str, str]:
        return {}


class PubMedAdapter(BaseHTTPAdapter):
    tool_name = "pubmed_search"
    source_type: SourceType = "pubmed"
    search_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
    fetch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"

    def __init__(
        self,
        *,
        ncbi_email: str | None = None,
        ncbi_tool: str | None = None,
        ncbi_api_key: str | None = None,
        cache: SimpleTTLCache[list[ExternalEvidenceItem]] | None = None,
        transport_factory: HTTPTransportFactory | None = None,
    ) -> None:
        super().__init__(cache=cache, transport_factory=transport_factory)
        self.ncbi_email = ncbi_email
        self.ncbi_tool = ncbi_tool
        self.ncbi_api_key = ncbi_api_key

    async def search(
        self,
        *,
        query: str,
        max_results: int,
        timeout_seconds: float,
    ) -> list[ExternalEvidenceItem]:
        cache_key = self._cache_key(query, max_results)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        search_data = await self._get_json(
            self.search_url,
            params=self._ncbi_params(
                {
                    "db": "pubmed",
                    "term": query,
                    "retmode": "json",
                    "retmax": max_results,
                }
            ),
            timeout_seconds=timeout_seconds,
        )
        pmids = search_data.get("esearchresult", {}).get("idlist", [])
        if not pmids:
            self.cache.set(cache_key, [])
            return []

        xml_text = await self._get_text(
            self.fetch_url,
            params=self._ncbi_params({"db": "pubmed", "id": ",".join(pmids), "retmode": "xml"}),
            timeout_seconds=timeout_seconds,
        )
        items = _parse_pubmed_xml(xml_text, query=query)
        self.cache.set(cache_key, items)
        return items

    def _ncbi_params(self, params: dict[str, Any]) -> dict[str, Any]:
        resolved = dict(params)
        if self.ncbi_email:
            resolved["email"] = self.ncbi_email
        if self.ncbi_tool:
            resolved["tool"] = self.ncbi_tool
        if self.ncbi_api_key:
            resolved["api_key"] = self.ncbi_api_key
        return resolved


class SemanticScholarAdapter(BaseHTTPAdapter):
    tool_name = "semantic_scholar_search"
    source_type: SourceType = "semantic_scholar"
    search_url = "https://api.semanticscholar.org/graph/v1/paper/search"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        cache: SimpleTTLCache[list[ExternalEvidenceItem]] | None = None,
        transport_factory: HTTPTransportFactory | None = None,
    ) -> None:
        super().__init__(cache=cache, transport_factory=transport_factory)
        self.api_key = api_key

    async def search(
        self,
        *,
        query: str,
        max_results: int,
        timeout_seconds: float,
    ) -> list[ExternalEvidenceItem]:
        cache_key = self._cache_key(query, max_results)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        await _wait_for_semantic_scholar_rate_limit()
        data = await self._get_json(
            self.search_url,
            params={
                "query": query,
                "limit": max_results,
                "fields": "paperId,title,abstract,authors,year,url,venue,externalIds",
            },
            timeout_seconds=timeout_seconds,
        )
        now = datetime.now(UTC)
        items = []
        for paper in data.get("data", []):
            if not isinstance(paper, dict):
                continue
            title = _clean_text(paper.get("title")) or "Untitled Semantic Scholar result"
            summary = _clean_text(paper.get("abstract"))
            species_context = _species_context_for_source(
                source_type="semantic_scholar",
                title=title,
                summary=summary,
            )
            evidence_tier = _evidence_tier_for_source(
                source_type="semantic_scholar",
                title=title,
                summary=summary,
                species_context=species_context,
            )
            items.append(
                ExternalEvidenceItem(
                    source_type="semantic_scholar",
                    source_name="Semantic Scholar",
                    title=title,
                    abstract_or_summary=summary,
                    authors=[
                        author.get("name")
                        for author in paper.get("authors", [])
                        if isinstance(author, dict) and author.get("name")
                    ],
                    year_or_date=str(paper.get("year")) if paper.get("year") else None,
                    url=paper.get("url"),
                    external_id=paper.get("paperId"),
                    doi=(paper.get("externalIds") or {}).get("DOI"),
                    journal_or_venue=paper.get("venue"),
                    relevance_reason="Semantic Scholar result returned for the Discovery Lab query.",
                    evidence_tier=evidence_tier,
                    species_context=species_context,
                    translation_limitation=_translation_limitation(evidence_tier, species_context),
                    retrieved_at=now,
                )
            )
        items = items[:max_results]
        self.cache.set(cache_key, items)
        return items

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            return {}
        return {"x-api-key": self.api_key}


async def _wait_for_semantic_scholar_rate_limit() -> None:
    global _SEMANTIC_SCHOLAR_LAST_REQUEST_AT
    async with _SEMANTIC_SCHOLAR_RATE_LIMIT_LOCK:
        elapsed = time.monotonic() - _SEMANTIC_SCHOLAR_LAST_REQUEST_AT
        if elapsed < SEMANTIC_SCHOLAR_MIN_INTERVAL_SECONDS:
            await asyncio.sleep(SEMANTIC_SCHOLAR_MIN_INTERVAL_SECONDS - elapsed)
        _SEMANTIC_SCHOLAR_LAST_REQUEST_AT = time.monotonic()


class OpenTargetsAdapter(BaseHTTPAdapter):
    tool_name = "open_targets_associations"
    source_type: SourceType = "open_targets"
    graphql_url = "https://api.platform.opentargets.org/api/v4/graphql"

    async def search(
        self,
        *,
        query: str,
        max_results: int,
        timeout_seconds: float,
    ) -> list[ExternalEvidenceItem]:
        cache_key = self._cache_key(query, max_results)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        disease_ids = await self._resolve_disease_ids(query=query, timeout_seconds=timeout_seconds)
        if not disease_ids:
            self.cache.set(cache_key, [])
            return []

        now = datetime.now(UTC)
        items: list[ExternalEvidenceItem] = []
        seen: set[str] = set()
        for disease_id, disease_name in disease_ids:
            rows = await self._associated_targets(
                disease_id=disease_id,
                timeout_seconds=timeout_seconds,
            )
            for row in rows:
                item = _normalize_open_targets_association(
                    row,
                    disease_id=disease_id,
                    disease_name=disease_name,
                    now=now,
                    query=query,
                )
                if item is None or item.source_key in seen:
                    continue
                seen.add(item.source_key)
                items.append(item)
                if len(items) >= max_results:
                    self.cache.set(cache_key, items)
                    return items

        self.cache.set(cache_key, items)
        return items

    async def _resolve_disease_ids(
        self,
        *,
        query: str,
        timeout_seconds: float,
    ) -> list[tuple[str, str]]:
        resolved: list[tuple[str, str]] = []
        seen: set[str] = set()
        for candidate in _open_targets_candidate_queries(query):
            data = await self._post_json(
                self.graphql_url,
                json_payload={
                    "query": OPEN_TARGETS_SEARCH_QUERY,
                    "variables": {"queryString": candidate},
                },
                timeout_seconds=timeout_seconds,
            )
            hits = data.get("data", {}).get("search", {}).get("hits", [])
            for hit in hits:
                if not isinstance(hit, dict) or hit.get("entity") != "disease":
                    continue
                disease = hit.get("object")
                if not isinstance(disease, dict):
                    continue
                disease_id = hit.get("id") or disease.get("id")
                disease_name = disease.get("name")
                if not isinstance(disease_id, str) or not isinstance(disease_name, str):
                    continue
                if disease_id in seen:
                    continue
                seen.add(disease_id)
                resolved.append((disease_id, disease_name))
                break
            if len(resolved) >= 3:
                break
        return resolved

    async def _associated_targets(
        self,
        *,
        disease_id: str,
        timeout_seconds: float,
    ) -> list[dict[str, Any]]:
        data = await self._post_json(
            self.graphql_url,
            json_payload={
                "query": OPEN_TARGETS_DISEASE_TARGETS_QUERY,
                "variables": {"efoId": disease_id, "size": 8},
            },
            timeout_seconds=timeout_seconds,
        )
        rows = (
            data.get("data", {})
            .get("disease", {})
            .get("associatedTargets", {})
            .get("rows", [])
        )
        return [row for row in rows if isinstance(row, dict)]


class MonarchAdapter(BaseHTTPAdapter):
    tool_name = "monarch_associations"
    source_type: SourceType = "monarch"
    search_url = "https://api-v3.monarchinitiative.org/v3/api/search"
    association_url = "https://api-v3.monarchinitiative.org/v3/api/association"

    async def search(
        self,
        *,
        query: str,
        max_results: int,
        timeout_seconds: float,
    ) -> list[ExternalEvidenceItem]:
        cache_key = self._cache_key(query, max_results)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        entities = await self._search_entities(
            query=query,
            timeout_seconds=timeout_seconds,
        )
        now = datetime.now(UTC)
        items: list[ExternalEvidenceItem] = []
        seen: set[str] = set()
        for entity in entities:
            rows = await self._association_rows(entity=entity, timeout_seconds=timeout_seconds)
            for row in rows:
                item = _normalize_monarch_association(row, now=now, query=query)
                if item is None or item.source_key in seen:
                    continue
                seen.add(item.source_key)
                items.append(item)
                if len(items) >= max_results:
                    self.cache.set(cache_key, items)
                    return items

        self.cache.set(cache_key, items)
        return items

    async def _search_entities(
        self,
        *,
        query: str,
        timeout_seconds: float,
    ) -> list[dict[str, Any]]:
        data = await self._get_json(
            self.search_url,
            params={"q": query, "limit": 6},
            timeout_seconds=timeout_seconds,
        )
        preferred_categories = {
            "biolink:Disease",
            "biolink:PhenotypicFeature",
            "biolink:Gene",
        }
        entities = [
            item
            for item in data.get("items", [])
            if isinstance(item, dict) and item.get("category") in preferred_categories
        ]
        return entities[:3]

    async def _association_rows(
        self,
        *,
        entity: dict[str, Any],
        timeout_seconds: float,
    ) -> list[dict[str, Any]]:
        entity_id = entity.get("id")
        category = entity.get("category")
        if not isinstance(entity_id, str):
            return []
        requests: list[dict[str, Any]] = []
        if category == "biolink:Disease":
            requests.extend(
                [
                    {
                        "subject": entity_id,
                        "category": "biolink:DiseaseToPhenotypicFeatureAssociation",
                    },
                    {
                        "object": entity_id,
                        "category": "biolink:CausalGeneToDiseaseAssociation",
                    },
                    {
                        "object": entity_id,
                        "category": "biolink:CorrelatedGeneToDiseaseAssociation",
                    },
                ]
            )
        elif category == "biolink:PhenotypicFeature":
            requests.extend(
                [
                    {
                        "object": entity_id,
                        "category": "biolink:GeneToPhenotypicFeatureAssociation",
                    },
                    {
                        "object": entity_id,
                        "category": "biolink:GenotypeToPhenotypicFeatureAssociation",
                    },
                ]
            )
        elif category == "biolink:Gene":
            requests.extend(
                [
                    {
                        "subject": entity_id,
                        "category": "biolink:GeneToPhenotypicFeatureAssociation",
                    },
                    {
                        "subject": entity_id,
                        "category": "biolink:GeneToPathwayAssociation",
                    },
                ]
            )
        rows: list[dict[str, Any]] = []
        for params in requests[:3]:
            data = await self._get_json(
                self.association_url,
                params={**params, "limit": 4},
                timeout_seconds=timeout_seconds,
            )
            rows.extend(row for row in data.get("items", []) if isinstance(row, dict))
            if len(rows) >= 8:
                break
        return rows


class MGIAdapter(BaseHTTPAdapter):
    tool_name = "mgi_mousemine_search"
    source_type: SourceType = "mgi"
    search_url = "https://www.mousemine.org/mousemine/service/search"

    async def search(
        self,
        *,
        query: str,
        max_results: int,
        timeout_seconds: float,
    ) -> list[ExternalEvidenceItem]:
        cache_key = self._cache_key(query, max_results)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        data = await self._get_json(
            self.search_url,
            params={"q": _mgi_query(query), "format": "json"},
            timeout_seconds=timeout_seconds,
        )
        now = datetime.now(UTC)
        items: list[ExternalEvidenceItem] = []
        seen: set[str] = set()
        for result in data.get("results", []):
            item = _normalize_mgi_search_result(result, now=now, query=query)
            if item is None or item.source_key in seen:
                continue
            seen.add(item.source_key)
            items.append(item)
            if len(items) >= max_results:
                break
        self.cache.set(cache_key, items)
        return items


class ImagingDatasetRegistryAdapter(ExternalEvidenceAdapter):
    tool_name = "imaging_dataset_registry"
    source_type: SourceType = "imaging_dataset_registry"

    async def search(
        self,
        *,
        query: str,
        max_results: int,
        timeout_seconds: float,
    ) -> list[ExternalEvidenceItem]:
        del timeout_seconds
        query_terms = _imaging_query_terms(query)
        scored: list[tuple[int, dict[str, str]]] = []
        for entry in IMAGING_DATASET_REGISTRY:
            haystack = " ".join(
                [entry["name"], entry["source_type"], entry["summary"], entry.get("species", "")]
            ).lower()
            score = sum(1 for term in query_terms if term in haystack)
            if score > 0 or _query_mentions_retinal_imaging(query):
                scored.append((score, entry))
        scored.sort(key=lambda item: item[0], reverse=True)
        now = datetime.now(UTC)
        return [
            _normalize_curated_imaging_dataset(entry, now=now, query=query)
            for _, entry in scored[:max_results]
        ]


class BioImageArchiveAdapter(BaseHTTPAdapter):
    tool_name = "bioimage_archive_search"
    source_type: SourceType = "bioimage_archive"
    search_url = "https://www.ebi.ac.uk/biostudies/api/v1/search"

    async def search(
        self,
        *,
        query: str,
        max_results: int,
        timeout_seconds: float,
    ) -> list[ExternalEvidenceItem]:
        cache_key = self._cache_key(query, max_results)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached
        data = await self._get_json(
            self.search_url,
            params={"query": _bioimage_query(query), "pageSize": max_results},
            timeout_seconds=timeout_seconds,
        )
        studies = data.get("hits") or data.get("content") or data.get("studies") or []
        now = datetime.now(UTC)
        items = [
            item
            for item in (
                _normalize_bioimage_study(study, now=now, query=query)
                for study in (studies if isinstance(studies, list) else [])
            )
            if item is not None
        ][:max_results]
        self.cache.set(cache_key, items)
        return items


class IDRAdapter(BaseHTTPAdapter):
    tool_name = "idr_image_search"
    source_type: SourceType = "idr"
    search_url = "https://idr.openmicroscopy.org/searchengine/api/v1/resources/image/search/"

    async def search(
        self,
        *,
        query: str,
        max_results: int,
        timeout_seconds: float,
    ) -> list[ExternalEvidenceItem]:
        cache_key = self._cache_key(query, max_results)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached
        now = datetime.now(UTC)
        items: list[ExternalEvidenceItem] = []
        seen: set[str] = set()
        for key, value in _idr_queries(query):
            data = await self._get_json(
                self.search_url,
                params={"key": key, "value": value},
                timeout_seconds=timeout_seconds,
            )
            for result in _idr_results(data):
                item = _normalize_idr_image_result(result, now=now, query=query)
                if item is None or item.source_key in seen:
                    continue
                seen.add(item.source_key)
                items.append(item)
                if len(items) >= max_results:
                    self.cache.set(cache_key, items)
                    return items
        self.cache.set(cache_key, items)
        return items


class ClinicalTrialsAdapter(BaseHTTPAdapter):
    tool_name = "clinical_trials_search"
    source_type: SourceType = "clinical_trials"
    search_url = "https://clinicaltrials.gov/api/v2/studies"

    async def search(
        self,
        *,
        query: str,
        max_results: int,
        timeout_seconds: float,
    ) -> list[ExternalEvidenceItem]:
        cache_key = self._cache_key(query, max_results)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        data = await self._get_json(
            self.search_url,
            params={"query.term": query, "pageSize": max_results, "format": "json"},
            timeout_seconds=timeout_seconds,
        )
        now = datetime.now(UTC)
        items = [
            _normalize_clinical_trial(study, now=now)
            for study in data.get("studies", [])
            if isinstance(study, dict)
        ][:max_results]
        self.cache.set(cache_key, items)
        return items


class ExternalEvidenceToolset:
    def __init__(
        self,
        adapters: list[ExternalEvidenceAdapter],
        *,
        timeout_seconds: float,
        max_results_by_source: dict[SourceType, int],
    ) -> None:
        self.adapters = adapters
        self.timeout_seconds = timeout_seconds
        self.max_results_by_source = max_results_by_source

    async def search_all(self, query: str) -> list[EvidenceToolResult]:
        async def run_adapter(adapter: ExternalEvidenceAdapter) -> EvidenceToolResult:
            started_at = time.monotonic()
            max_results = self.max_results_by_source[adapter.source_type]
            try:
                items = await adapter.search(
                    query=query,
                    max_results=max_results,
                    timeout_seconds=self.timeout_seconds,
                )
                return EvidenceToolResult(
                    tool_name=adapter.tool_name,
                    source_type=adapter.source_type,
                    query=query,
                    max_results=max_results,
                    items=items,
                    latency_ms=int((time.monotonic() - started_at) * 1000),
                )
            except Exception as exc:
                return EvidenceToolResult(
                    tool_name=adapter.tool_name,
                    source_type=adapter.source_type,
                    query=query,
                    max_results=max_results,
                    error=str(exc),
                    latency_ms=int((time.monotonic() - started_at) * 1000),
                )

        return await asyncio.gather(*(run_adapter(adapter) for adapter in self.adapters))


def build_default_evidence_toolset(
    *,
    pubmed_max_results: int,
    semantic_scholar_max_results: int,
    clinical_trials_max_results: int,
    open_targets_max_results: int,
    monarch_max_results: int,
    mgi_max_results: int,
    imaging_dataset_registry_max_results: int,
    bioimage_archive_max_results: int,
    idr_max_results: int,
    timeout_seconds: float,
    ncbi_email: str | None = None,
    ncbi_tool: str | None = None,
    ncbi_api_key: str | None = None,
    semantic_scholar_api_key: str | None = None,
) -> ExternalEvidenceToolset:
    return ExternalEvidenceToolset(
        adapters=[
            PubMedAdapter(
                ncbi_email=ncbi_email,
                ncbi_tool=ncbi_tool,
                ncbi_api_key=ncbi_api_key,
            ),
            SemanticScholarAdapter(api_key=semantic_scholar_api_key),
            OpenTargetsAdapter(),
            MonarchAdapter(),
            MGIAdapter(),
            ImagingDatasetRegistryAdapter(),
            BioImageArchiveAdapter(),
            IDRAdapter(),
            ClinicalTrialsAdapter(),
        ],
        timeout_seconds=timeout_seconds,
        max_results_by_source={
            "pubmed": pubmed_max_results,
            "semantic_scholar": semantic_scholar_max_results,
            "clinical_trials": clinical_trials_max_results,
            "open_targets": open_targets_max_results,
            "monarch": monarch_max_results,
            "mgi": mgi_max_results,
            "imaging_dataset_registry": imaging_dataset_registry_max_results,
            "bioimage_archive": bioimage_archive_max_results,
            "idr": idr_max_results,
        },
    )


async def run_external_evidence_toolset(
    toolset: ExternalEvidenceToolset,
    query: str,
) -> list[EvidenceToolResult]:
    return await toolset.search_all(query)


def evidence_status_for_results(results: list[EvidenceToolResult]) -> str:
    from dasman.evidence.status import resolve_evidence_status

    return resolve_evidence_status(tool_results=results)


def all_tools_failed(results: list[EvidenceToolResult]) -> bool:
    return bool(results) and all(result.error for result in results)


def _parse_pubmed_xml(xml_text: str, *, query: str) -> list[ExternalEvidenceItem]:
    root = ET.fromstring(xml_text)
    now = datetime.now(UTC)
    items: list[ExternalEvidenceItem] = []
    for article in root.findall(".//PubmedArticle"):
        pmid = _first_text(article, ".//MedlineCitation/PMID")
        title = _clean_text(_first_text(article, ".//Article/ArticleTitle"))
        abstract = " ".join(
            filter(
                None,
                (
                    _clean_text(element_text(abstract_node))
                    for abstract_node in article.findall(".//Abstract/AbstractText")
                ),
            )
        )
        authors = _pubmed_authors(article)
        doi = _pubmed_doi(article)
        year_or_date = _pubmed_year_or_date(article)
        if not pmid and not title:
            continue
        species_context = _species_context_for_source(
            source_type="pubmed",
            title=title,
            summary=abstract,
        )
        evidence_tier = _evidence_tier_for_source(
            source_type="pubmed",
            title=title,
            summary=abstract,
            species_context=species_context,
        )
        items.append(
            ExternalEvidenceItem(
                source_type="pubmed",
                source_name="PubMed",
                title=title or "Untitled PubMed result",
                abstract_or_summary=abstract or None,
                authors=authors,
                year_or_date=year_or_date,
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else None,
                external_id=pmid,
                doi=doi,
                journal_or_venue=_clean_text(_first_text(article, ".//Journal/Title")),
                relevance_reason=f"PubMed result returned for query: {query}",
                evidence_tier=evidence_tier,
                species_context=species_context,
                translation_limitation=_translation_limitation(evidence_tier, species_context),
                retrieved_at=now,
            )
        )
    return items


def _normalize_clinical_trial(study: dict[str, Any], *, now: datetime) -> ExternalEvidenceItem:
    protocol = study.get("protocolSection", {})
    identification = protocol.get("identificationModule", {})
    status = protocol.get("statusModule", {})
    conditions = protocol.get("conditionsModule", {})
    interventions_module = protocol.get("armsInterventionsModule", {})
    description = protocol.get("descriptionModule", {})
    nct_id = identification.get("nctId")
    interventions = [
        intervention.get("name")
        for intervention in interventions_module.get("interventions", [])
        if isinstance(intervention, dict) and intervention.get("name")
    ]
    return ExternalEvidenceItem(
        source_type="clinical_trials",
        source_name="ClinicalTrials.gov",
        title=(
            _clean_text(identification.get("briefTitle")) or "Untitled ClinicalTrials.gov result"
        ),
        abstract_or_summary=_clean_text(description.get("briefSummary")),
        year_or_date=(
            status.get("studyFirstSubmitDate") or status.get("startDateStruct", {}).get("date")
        ),
        url=f"https://clinicaltrials.gov/study/{nct_id}" if nct_id else None,
        external_id=nct_id,
        trial_status=status.get("overallStatus"),
        conditions=[
            condition
            for condition in conditions.get("conditions", [])
            if isinstance(condition, str)
        ],
        interventions=interventions,
        relevance_reason="ClinicalTrials.gov result returned for the Discovery Lab query.",
        evidence_tier="human_evidence",
        species_context="human",
        translation_limitation=None,
        retrieved_at=now,
    )


def _normalize_open_targets_association(
    row: dict[str, Any],
    *,
    disease_id: str,
    disease_name: str,
    now: datetime,
    query: str,
) -> ExternalEvidenceItem | None:
    target = row.get("target")
    if not isinstance(target, dict):
        return None
    target_id = target.get("id")
    symbol = target.get("approvedSymbol")
    name = target.get("approvedName")
    score = row.get("score")
    if not isinstance(target_id, str) or not isinstance(symbol, str):
        return None
    datatype_scores = row.get("datatypeScores")
    mechanisms = _open_targets_datatype_summary(datatype_scores)
    score_text = f"{float(score):.3f}" if isinstance(score, (int, float)) else "not reported"
    summary_parts = [
        f"Open Targets links {symbol} ({name or 'target name unavailable'}) to {disease_name}.",
        f"Overall target-disease association score: {score_text}.",
    ]
    if mechanisms:
        summary_parts.append(f"Evidence datatype scores: {mechanisms}.")
    return ExternalEvidenceItem(
        source_type="open_targets",
        source_name="Open Targets Platform",
        title=f"{symbol} - {disease_name} target association",
        abstract_or_summary=" ".join(summary_parts),
        url=f"https://platform.opentargets.org/evidence/{target_id}/{disease_id}",
        external_id=f"{target_id}:{disease_id}",
        journal_or_venue="Open Targets Platform",
        relevance_reason=(
            "Open Targets target-disease association returned for mechanism and "
            f"biological-plausibility context. Query: {query}"
        ),
        evidence_tier="mechanism_evidence",
        species_context="mixed",
        translation_limitation=(
            "Target-disease association evidence supports mechanism plausibility; it is not direct "
            "clinical proof for the proposed research direction."
        ),
        retrieved_at=now,
    )


def _normalize_monarch_association(
    row: dict[str, Any],
    *,
    now: datetime,
    query: str,
) -> ExternalEvidenceItem | None:
    subject_label = _clean_text(row.get("subject_label")) or _clean_text(row.get("subject"))
    object_label = _clean_text(row.get("object_label")) or _clean_text(row.get("object"))
    predicate = _clean_text(row.get("predicate")) or "associated_with"
    if not subject_label or not object_label:
        return None
    subject_id = _clean_text(row.get("subject"))
    object_id = _clean_text(row.get("object"))
    category = _clean_text(row.get("category"))
    knowledge_source = _clean_text(row.get("primary_knowledge_source"))
    species_context = _species_context_from_labels(
        [
            row.get("subject_taxon_label"),
            row.get("object_taxon_label"),
            row.get("species_context_qualifier_label"),
        ]
    )
    evidence_tier = _evidence_tier_for_source(
        source_type="monarch",
        title=f"{subject_label} {object_label}",
        summary=f"{category or ''} {predicate}",
        species_context=species_context,
    )
    summary_parts = [
        f"Monarch association: {subject_label} {predicate.replace('biolink:', '')} {object_label}.",
    ]
    if category:
        summary_parts.append(f"Association category: {category}.")
    if knowledge_source:
        summary_parts.append(f"Primary knowledge source: {knowledge_source}.")
    return ExternalEvidenceItem(
        source_type="monarch",
        source_name="Monarch Initiative",
        title=f"{subject_label} - {object_label}",
        abstract_or_summary=" ".join(summary_parts),
        url=_monarch_url(subject_id or object_id),
        external_id=_clean_text(row.get("id")) or f"{subject_id}:{object_id}",
        journal_or_venue="Monarch Initiative",
        relevance_reason=(
            "Monarch cross-species gene/phenotype/disease association returned for "
            f"translational reasoning. Query: {query}"
        ),
        evidence_tier=evidence_tier,
        species_context=species_context,
        translation_limitation=_translation_limitation(evidence_tier, species_context),
        retrieved_at=now,
    )


def _normalize_mgi_search_result(
    result: dict[str, Any],
    *,
    now: datetime,
    query: str,
) -> ExternalEvidenceItem | None:
    result_type = _clean_text(result.get("type"))
    if result_type not in {"Genotype", "Allele", "Gene", "ProteinCodingGene", "MPTerm", "Publication"}:
        return None
    fields = result.get("fields")
    if not isinstance(fields, dict):
        return None
    title = (
        _clean_text(fields.get("title"))
        or _clean_text(fields.get("symbol"))
        or _clean_text(fields.get("name"))
        or _clean_text(fields.get("primaryIdentifier"))
    )
    if not title:
        return None
    external_id = (
        _clean_text(fields.get("mgiJnum"))
        or _clean_text(fields.get("primaryIdentifier"))
        or _clean_text(str(result.get("id")) if result.get("id") is not None else None)
    )
    summary_parts = [f"MouseMine returned {result_type} evidence relevant to {query}."]
    for key, label in [
        ("symbol", "Symbol"),
        ("organism.commonName", "Organism"),
        ("sequenceOntologyTerm.name", "Feature type"),
        ("pubMedId", "PubMed ID"),
        ("journal", "Journal"),
        ("year", "Year"),
        ("firstAuthor", "First author"),
    ]:
        value = fields.get(key)
        if value:
            summary_parts.append(f"{label}: {value}.")
    evidence_tier = "animal_model_evidence" if result_type != "Publication" else "mechanism_evidence"
    if result_type == "Publication" and _contains_cell_context(title):
        evidence_tier = "in_vitro_cell_evidence"
    return ExternalEvidenceItem(
        source_type="mgi",
        source_name="MGI / MouseMine",
        title=title,
        abstract_or_summary=" ".join(summary_parts),
        url=_mgi_url(result_type=result_type, external_id=external_id),
        external_id=external_id,
        journal_or_venue=_clean_text(fields.get("journal")) or "MGI / MouseMine",
        year_or_date=str(fields.get("year")) if fields.get("year") else None,
        relevance_reason=(
            "MGI MouseMine result returned for mouse model, phenotype, allele, or "
            f"rodent mechanism evidence. Query: {query}"
        ),
        evidence_tier=evidence_tier,
        species_context="mouse",
        translation_limitation=_translation_limitation(evidence_tier, "mouse"),
        retrieved_at=now,
    )


def _normalize_curated_imaging_dataset(
    entry: dict[str, str],
    *,
    now: datetime,
    query: str,
) -> ExternalEvidenceItem:
    imaging_source_type = entry["source_type"]
    species_context = entry.get("species", "unknown")
    title = entry["name"]
    return ExternalEvidenceItem(
        source_type="imaging_dataset_registry",
        source_name="Curated Imaging Dataset Registry",
        title=title,
        abstract_or_summary=entry["summary"],
        url=entry.get("url"),
        external_id=_slug(title),
        journal_or_venue="Curated imaging dataset registry",
        relevance_reason=(
            "Curated retinal/OCT imaging dataset entry returned for research dataset discovery. "
            f"Query: {query}"
        ),
        evidence_tier="imaging_dataset_evidence",
        species_context=species_context,  # type: ignore[arg-type]
        translation_limitation=_imaging_translation_limitation(imaging_source_type, species_context),
        imaging_source_type=imaging_source_type,  # type: ignore[arg-type]
        dataset_reuse_opportunity=(
            "Potential reusable public imaging dataset for feasibility checks, benchmarking, or "
            "external validation if access terms and cohort relevance fit the research question."
        ),
        access_notes=entry.get("access_notes"),
        license_notes=entry.get("license_notes"),
        retrieved_at=now,
    )


def _normalize_bioimage_study(
    study: dict[str, Any],
    *,
    now: datetime,
    query: str,
) -> ExternalEvidenceItem | None:
    accession = _clean_text(
        study.get("accession")
        or study.get("accno")
        or study.get("id")
        or study.get("accessionNumber")
    )
    title = _clean_text(study.get("title") or study.get("name"))
    if not title and not accession:
        return None
    summary = _clean_text(
        study.get("description")
        or study.get("abstract")
        or study.get("summary")
        or study.get("content")
    )
    text = f"{title or ''} {summary or ''} {query}"
    imaging_source_type = _imaging_source_type_for_text(text, default="biological_imaging_dataset")
    species_context = _species_context_for_source(
        source_type="bioimage_archive",
        title=title,
        summary=summary,
    )
    return ExternalEvidenceItem(
        source_type="bioimage_archive",
        source_name="BioImage Archive",
        title=title or f"BioImage Archive study {accession}",
        abstract_or_summary=summary,
        url=f"https://www.ebi.ac.uk/biostudies/bioimages/studies/{accession}" if accession else None,
        external_id=accession,
        journal_or_venue="BioImage Archive",
        relevance_reason=(
            "BioImage Archive result returned for biological imaging dataset discovery. "
            f"Query: {query}"
        ),
        evidence_tier="imaging_dataset_evidence",
        species_context=species_context,  # type: ignore[arg-type]
        translation_limitation=_imaging_translation_limitation(
            imaging_source_type,
            species_context,
        ),
        imaging_source_type=imaging_source_type,  # type: ignore[arg-type]
        dataset_reuse_opportunity=(
            "Potential reusable biological imaging dataset for mechanism exploration, method "
            "development, or validation if metadata, access, and licensing are appropriate."
        ),
        access_notes="Use BioImage Archive study access/download links; verify files and metadata before reuse.",
        license_notes="License and reuse terms must be verified on the BioImage Archive study page.",
        retrieved_at=now,
    )


def _normalize_idr_image_result(
    result: dict[str, Any],
    *,
    now: datetime,
    query: str,
) -> ExternalEvidenceItem | None:
    image_id = result.get("id") or result.get("image_id")
    key_values = result.get("key_values")
    annotations = _idr_key_values(key_values)
    title = (
        annotations.get("Study Title")
        or annotations.get("Dataset Name")
        or annotations.get("Name")
        or (f"IDR image result {image_id}" if image_id is not None else None)
    )
    if not title:
        return None
    text = " ".join([title, *annotations.values(), query])
    imaging_source_type = _imaging_source_type_for_text(text, default="biological_imaging_dataset")
    species_context = _species_context_for_source(source_type="idr", title=title, summary=text)
    external_id = str(image_id) if image_id is not None else _slug(title)
    return ExternalEvidenceItem(
        source_type="idr",
        source_name="Image Data Resource",
        title=title,
        abstract_or_summary=_compact_annotation_summary(annotations),
        url=f"https://idr.openmicroscopy.org/webclient/?show=image-{external_id}",
        external_id=external_id,
        journal_or_venue="Image Data Resource",
        relevance_reason=(
            "IDR image metadata result returned for biological imaging dataset discovery. "
            f"Query: {query}"
        ),
        evidence_tier="imaging_dataset_evidence",
        species_context=species_context,  # type: ignore[arg-type]
        translation_limitation=_imaging_translation_limitation(
            imaging_source_type,
            species_context,
        ),
        imaging_source_type=imaging_source_type,  # type: ignore[arg-type]
        dataset_reuse_opportunity=(
            "Potential reusable IDR imaging resource for microscopy, phenotype, or biological "
            "mechanism exploration if study-level metadata and licensing fit."
        ),
        access_notes="IDR exposes public image metadata and viewers; verify study-level files before reuse.",
        license_notes="IDR website states CC BY 4.0 for site content; verify dataset-specific reuse terms.",
        retrieved_at=now,
    )


def _open_targets_datatype_summary(datatype_scores: Any) -> str | None:
    if not isinstance(datatype_scores, list):
        return None
    parts: list[str] = []
    for item in datatype_scores:
        if not isinstance(item, dict):
            continue
        datatype = item.get("id")
        score = item.get("score")
        if isinstance(datatype, str) and isinstance(score, (int, float)) and score > 0:
            parts.append(f"{datatype}={float(score):.2f}")
    return ", ".join(parts[:5]) or None


def _open_targets_candidate_queries(query: str) -> list[str]:
    lowered = query.lower()
    candidates: list[str] = []
    phrase_map = [
        ("retinopathy", "diabetic retinopathy"),
        ("kidney", "diabetic kidney disease"),
        ("nephropathy", "diabetic kidney disease"),
        ("obesity", "obesity"),
        ("inflammation", "inflammation"),
        ("inflammatory", "inflammation"),
        ("type 2", "type 2 diabetes mellitus"),
        ("t2d", "type 2 diabetes mellitus"),
        ("diabetes", "type 2 diabetes mellitus"),
    ]
    for marker, phrase in phrase_map:
        if marker in lowered and phrase not in candidates:
            candidates.append(phrase)
    if not candidates:
        candidates.append(query[:120])
    return candidates[:4]


def _mgi_query(query: str) -> str:
    lowered = query.lower()
    if any(term in lowered for term in ("mouse", "mice", "murine", "rodent", "rat", "model")):
        return query
    return f"{query} mouse model diabetes phenotype"


def _imaging_query_terms(query: str) -> list[str]:
    return [
        term
        for term in query.lower().replace("/", " ").replace("-", " ").split()
        if len(term) >= 3
    ]


def _query_mentions_retinal_imaging(query: str) -> bool:
    lowered = query.lower()
    return any(
        term in lowered
        for term in (
            "retina",
            "retinal",
            "retinopathy",
            "fundus",
            "oct",
            "macular",
            "dme",
            "eye",
            "ophthalm",
        )
    )


def _bioimage_query(query: str) -> str:
    lowered = query.lower()
    imaging_terms = ["microscopy", "histology", "cell imaging", "bioimage", "animal imaging"]
    if any(term in lowered for term in imaging_terms):
        return query
    return f"{query} microscopy OR histology OR bioimage"


def _idr_queries(query: str) -> list[tuple[str, str]]:
    terms = _imaging_query_terms(query)
    preferred = [
        term
        for term in terms
        if term
        in {
            "diabetes",
            "insulin",
            "glucose",
            "retina",
            "retinal",
            "kidney",
            "nephropathy",
            "neuropathy",
            "obesity",
            "islet",
            "beta",
            "cell",
        }
    ]
    values = preferred[:2] or terms[:2] or ["diabetes"]
    return [("Gene Symbol", value.upper()) for value in values] + [
        ("Phenotype Term Name", value) for value in values
    ]


def _idr_results(data: dict[str, Any]) -> list[dict[str, Any]]:
    results = data.get("results")
    if isinstance(results, dict):
        nested = results.get("results")
        if isinstance(nested, list):
            return [item for item in nested if isinstance(item, dict)]
    if isinstance(results, list):
        return [item for item in results if isinstance(item, dict)]
    return []


def _idr_key_values(value: Any) -> dict[str, str]:
    annotations: dict[str, str] = {}
    if not isinstance(value, list):
        return annotations
    for item in value:
        if not isinstance(item, dict):
            continue
        name = _clean_text(item.get("name") or item.get("key"))
        annotation_value = _clean_text(item.get("value") or item.get("Value"))
        if name and annotation_value:
            annotations[name] = annotation_value
    return annotations


def _compact_annotation_summary(annotations: dict[str, str]) -> str | None:
    parts = [f"{key}: {value}" for key, value in list(annotations.items())[:8]]
    return ". ".join(parts) or None


def _imaging_source_type_for_text(
    text: str,
    *,
    default: str,
) -> str:
    lowered = text.lower()
    if any(term in lowered for term in ("oct", "optical coherence", "macular", "dme")):
        return "oct_dataset"
    if any(term in lowered for term in ("retina", "retinal", "retinopathy", "fundus")):
        return "retinal_dataset"
    if any(term in lowered for term in ("histology", "histological", "tissue section")):
        return "histology_dataset"
    if any(term in lowered for term in ("mouse", "mice", "murine", "rat", "zebrafish", "animal")):
        return "animal_imaging_dataset"
    if any(term in lowered for term in ("microscopy", "confocal", "fluorescence", "widefield")):
        return "microscopy_dataset"
    return default


def _imaging_translation_limitation(imaging_source_type: str, species_context: str) -> str:
    if imaging_source_type in {"retinal_dataset", "oct_dataset"}:
        return (
            "Public retinal/OCT datasets are research resources for benchmarking or validation; "
            "dataset relevance may not equal GCC/Kuwait or local population validity."
        )
    if species_context in {"mouse", "rat", "cell"} or imaging_source_type in {
        "animal_imaging_dataset",
        "microscopy_dataset",
        "histology_dataset",
        "biological_imaging_dataset",
    }:
        return (
            "Biological, microscopy, histology, cell, or animal imaging datasets can support "
            "mechanism and method development, but they are not diagnostic tools or direct human "
            "clinical proof."
        )
    return (
        "Imaging datasets support research design and reuse opportunities; clinical and local "
        "population validity require separate validation."
    )


def _slug(value: str) -> str:
    return "-".join(
        part
        for part in "".join(char.lower() if char.isalnum() else " " for char in value).split()
        if part
    )[:120]


def _monarch_url(identifier: str | None) -> str | None:
    if not identifier:
        return None
    return f"https://monarchinitiative.org/{identifier}"


def _mgi_url(*, result_type: str | None, external_id: str | None) -> str | None:
    if not external_id:
        return "https://www.mousemine.org/mousemine"
    if str(external_id).startswith("J:"):
        return f"https://www.informatics.jax.org/reference/{external_id}"
    if str(external_id).startswith("MGI:"):
        return f"https://www.informatics.jax.org/accession/{external_id}"
    if result_type == "Publication":
        return "https://www.informatics.jax.org/reference"
    return "https://www.informatics.jax.org/"


def _species_context_from_labels(values: list[Any]) -> str:
    labels = " ".join(str(value or "").lower() for value in values)
    has_human = "homo sapiens" in labels or "human" in labels
    has_mouse = "mus musculus" in labels or "mouse" in labels or "mice" in labels
    has_rat = "rattus norvegicus" in labels or "rat" in labels
    if sum([has_human, has_mouse, has_rat]) > 1:
        return "mixed"
    if has_human:
        return "human"
    if has_mouse:
        return "mouse"
    if has_rat:
        return "rat"
    if _contains_cell_context(labels):
        return "cell"
    return "unknown"


def _evidence_tier_for_source(
    *,
    source_type: SourceType,
    title: str | None,
    summary: str | None,
    species_context: str | None = None,
) -> str:
    text = f"{title or ''} {summary or ''}".lower()
    if source_type in {"imaging_dataset_registry", "bioimage_archive", "idr"}:
        return "imaging_dataset_evidence"
    if source_type == "clinical_trials":
        return "human_evidence"
    if source_type == "open_targets":
        return "mechanism_evidence"
    if source_type == "mgi":
        return "animal_model_evidence"
    if species_context in {"mouse", "rat"}:
        return "animal_model_evidence"
    if species_context == "human":
        return "human_evidence"
    if _contains_cell_context(text):
        return "in_vitro_cell_evidence"
    if any(term in text for term in ("mouse", "mice", "murine", "rodent", "rat", "db/db", "nod")):
        return "animal_model_evidence"
    if any(term in text for term in ("pathway", "gene", "target", "phenotype", "association")):
        return "mechanism_evidence"
    return "mechanism_evidence"


def _species_context_for_source(
    *,
    source_type: SourceType,
    title: str | None,
    summary: str | None,
) -> str:
    text = f"{title or ''} {summary or ''}".lower()
    if source_type == "clinical_trials":
        return "human"
    if source_type == "mgi":
        return "mouse"
    if source_type == "open_targets":
        return "mixed"
    if source_type in {"imaging_dataset_registry", "bioimage_archive", "idr"}:
        if any(term in text for term in ("mouse", "mice", "murine")):
            return "mouse"
        if " rat" in f" {text}" or "rats" in text:
            return "rat"
        if _contains_cell_context(text):
            return "cell"
        if any(term in text for term in ("human", "patient", "retinal", "fundus", "oct")):
            return "human"
        return "unknown"
    has_human = any(term in text for term in ("human", "patient", "clinical trial"))
    has_mouse = any(term in text for term in ("mouse", "mice", "murine", "db/db", "nod"))
    has_rat = " rat" in f" {text}" or "rats" in text
    if sum([has_human, has_mouse, has_rat]) > 1:
        return "mixed"
    if has_human:
        return "human"
    if has_mouse:
        return "mouse"
    if has_rat:
        return "rat"
    if _contains_cell_context(text):
        return "cell"
    return "unknown"


def _contains_cell_context(text: str | None) -> bool:
    lowered = str(text or "").lower()
    return any(
        term in lowered
        for term in (
            "in vitro",
            "cell culture",
            "cell line",
            "cultured cell",
            "organoid",
            "islet cell",
            "beta-cell",
            "β-cell",
        )
    )


def _translation_limitation(evidence_tier: str, species_context: str) -> str | None:
    if evidence_tier == "animal_model_evidence" or species_context in {"mouse", "rat"}:
        return (
            "Animal model evidence can support biological plausibility and mechanism selection, "
            "but it is not direct human clinical proof."
        )
    if evidence_tier == "in_vitro_cell_evidence" or species_context == "cell":
        return (
            "Cell or in vitro evidence can support mechanism plausibility, but it requires animal "
            "and human validation before clinical interpretation."
        )
    if evidence_tier == "mechanism_evidence":
        return (
            "Mechanism evidence supports plausibility and target selection; it does not by itself "
            "establish clinical benefit or causality in humans."
        )
    return None


def _pubmed_authors(article: ET.Element) -> list[str]:
    authors: list[str] = []
    for author in article.findall(".//AuthorList/Author"):
        collective = _first_text(author, "CollectiveName")
        if collective:
            authors.append(collective)
            continue
        last_name = _first_text(author, "LastName")
        initials = _first_text(author, "Initials")
        if last_name:
            authors.append(" ".join(part for part in [last_name, initials] if part))
    return authors


def _pubmed_doi(article: ET.Element) -> str | None:
    for element in article.findall(".//ArticleId"):
        if element.attrib.get("IdType") == "doi" and element.text:
            return element.text.strip()
    for element in article.findall(".//ELocationID"):
        if element.attrib.get("EIdType") == "doi" and element.text:
            return element.text.strip()
    return None


def _pubmed_year_or_date(article: ET.Element) -> str | None:
    year = _first_text(article, ".//PubDate/Year")
    if year:
        return year
    return _first_text(article, ".//PubDate/MedlineDate")


def _first_text(root: ET.Element, path: str) -> str | None:
    element = root.find(path)
    return element_text(element)


def element_text(element: ET.Element | None) -> str | None:
    if element is None:
        return None
    return "".join(element.itertext()).strip()


def _clean_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(html.unescape(value).split())
    return cleaned or None
