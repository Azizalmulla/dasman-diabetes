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
        items = [
            ExternalEvidenceItem(
                source_type="semantic_scholar",
                source_name="Semantic Scholar",
                title=_clean_text(paper.get("title")) or "Untitled Semantic Scholar result",
                abstract_or_summary=_clean_text(paper.get("abstract")),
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
                retrieved_at=now,
            )
            for paper in data.get("data", [])
            if isinstance(paper, dict)
        ][:max_results]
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
            ClinicalTrialsAdapter(),
        ],
        timeout_seconds=timeout_seconds,
        max_results_by_source={
            "pubmed": pubmed_max_results,
            "semantic_scholar": semantic_scholar_max_results,
            "clinical_trials": clinical_trials_max_results,
            "open_targets": open_targets_max_results,
        },
    )


async def run_external_evidence_toolset(
    toolset: ExternalEvidenceToolset,
    query: str,
) -> list[EvidenceToolResult]:
    return await toolset.search_all(query)


def evidence_status_for_results(results: list[EvidenceToolResult]) -> str:
    items = [item for result in results for item in result.items]
    errors = [result for result in results if result.error]
    if not items:
        return "no_external_evidence_found"
    if errors:
        return "partial_external_evidence"
    return "real_external_evidence"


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
