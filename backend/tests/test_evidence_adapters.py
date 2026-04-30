import httpx
import pytest

from dasman.evidence.adapters import (
    BioImageArchiveAdapter,
    ClinicalTrialsAdapter,
    ExternalEvidenceToolset,
    IDRAdapter,
    ImagingDatasetRegistryAdapter,
    MGIAdapter,
    MonarchAdapter,
    OpenTargetsAdapter,
    PubMedAdapter,
    SemanticScholarAdapter,
    evidence_status_for_results,
)


@pytest.mark.asyncio
async def test_pubmed_adapter_normalizes_efetch_xml() -> None:
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if "esearch.fcgi" in str(request.url):
            return httpx.Response(200, json={"esearchresult": {"idlist": ["12345"]}})
        return httpx.Response(
            200,
            text="""
            <PubmedArticleSet>
              <PubmedArticle>
                <MedlineCitation>
                  <PMID>12345</PMID>
                  <Article>
                    <ArticleTitle>Diabetes discovery paper</ArticleTitle>
                    <Abstract><AbstractText>Summary text.</AbstractText></Abstract>
                    <Journal>
                      <Title>Diabetes Journal</Title>
                      <JournalIssue><PubDate><Year>2024</Year></PubDate></JournalIssue>
                    </Journal>
                    <AuthorList>
                      <Author><LastName>Smith</LastName><Initials>J</Initials></Author>
                    </AuthorList>
                    <ELocationID EIdType="doi">10.1000/example</ELocationID>
                  </Article>
                </MedlineCitation>
                <PubmedData>
                  <ArticleIdList>
                    <ArticleId IdType="doi">10.1000/example</ArticleId>
                  </ArticleIdList>
                </PubmedData>
              </PubmedArticle>
            </PubmedArticleSet>
            """,
        )

    adapter = PubMedAdapter(
        ncbi_email="research@example.org",
        ncbi_tool="dasman-test",
        ncbi_api_key="ncbi-key",
        transport_factory=lambda: httpx.MockTransport(handler),
    )
    items = await adapter.search(query="diabetes", max_results=1, timeout_seconds=2)

    assert items[0].source_type == "pubmed"
    assert items[0].source_name == "PubMed"
    assert items[0].title == "Diabetes discovery paper"
    assert items[0].external_id == "12345"
    assert items[0].to_dict()["source_id"] == "pubmed:12345"
    assert items[0].doi == "10.1000/example"
    assert items[0].authors == ["Smith J"]
    assert items[0].url == "https://pubmed.ncbi.nlm.nih.gov/12345/"
    assert items[0].evidence_tier == "mechanism_evidence"
    assert items[0].species_context == "unknown"
    assert "email=research%40example.org" in str(seen_requests[0].url)
    assert "tool=dasman-test" in str(seen_requests[0].url)
    assert "api_key=ncbi-key" in str(seen_requests[0].url)


@pytest.mark.asyncio
async def test_semantic_scholar_adapter_normalizes_response() -> None:
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "paperId": "paper-1",
                        "title": "Semantic diabetes paper",
                        "abstract": "Abstract",
                        "authors": [{"name": "A Researcher"}],
                        "year": 2023,
                        "url": "https://semanticscholar.org/paper-1",
                        "venue": "Venue",
                        "externalIds": {"DOI": "10.2000/example"},
                    }
                ]
            },
        )

    adapter = SemanticScholarAdapter(
        api_key="semantic-key",
        transport_factory=lambda: httpx.MockTransport(handler),
    )
    items = await adapter.search(query="diabetes", max_results=1, timeout_seconds=2)

    assert items[0].source_type == "semantic_scholar"
    assert items[0].external_id == "paper-1"
    assert items[0].doi == "10.2000/example"
    assert items[0].journal_or_venue == "Venue"
    assert seen_requests[0].headers["x-api-key"] == "semantic-key"


@pytest.mark.asyncio
async def test_clinical_trials_adapter_normalizes_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "studies": [
                    {
                        "protocolSection": {
                            "identificationModule": {
                                "nctId": "NCT12345678",
                                "briefTitle": "Trial title",
                            },
                            "statusModule": {
                                "overallStatus": "RECRUITING",
                                "studyFirstSubmitDate": "2024-01-01",
                            },
                            "conditionsModule": {"conditions": ["Type 2 Diabetes"]},
                            "armsInterventionsModule": {"interventions": [{"name": "Metformin"}]},
                            "descriptionModule": {"briefSummary": "Trial summary"},
                        }
                    }
                ]
            },
        )

    adapter = ClinicalTrialsAdapter(transport_factory=lambda: httpx.MockTransport(handler))
    items = await adapter.search(query="diabetes", max_results=1, timeout_seconds=2)

    assert items[0].source_type == "clinical_trials"
    assert items[0].external_id == "NCT12345678"
    assert items[0].trial_status == "RECRUITING"
    assert items[0].conditions == ["Type 2 Diabetes"]
    assert items[0].interventions == ["Metformin"]
    assert items[0].evidence_tier == "human_evidence"
    assert items[0].species_context == "human"


@pytest.mark.asyncio
async def test_open_targets_adapter_normalizes_target_associations() -> None:
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        body = request.content.decode()
        if "OpenTargetsDiseaseSearch" in body:
            return httpx.Response(
                200,
                json={
                    "data": {
                        "search": {
                            "hits": [
                                {
                                    "id": "EFO_0001360",
                                    "entity": "disease",
                                    "object": {
                                        "id": "EFO_0001360",
                                        "name": "type 2 diabetes mellitus",
                                    },
                                }
                            ]
                        }
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "data": {
                    "disease": {
                        "id": "EFO_0001360",
                        "name": "type 2 diabetes mellitus",
                        "associatedTargets": {
                            "rows": [
                                {
                                    "score": 0.91,
                                    "target": {
                                        "id": "ENSG00000132170",
                                        "approvedSymbol": "PPARG",
                                        "approvedName": "peroxisome proliferator activated receptor gamma",
                                    },
                                    "datatypeScores": [
                                        {"id": "genetic_association", "score": 0.8},
                                        {"id": "known_drug", "score": 0.6},
                                    ],
                                }
                            ]
                        },
                    }
                }
            },
        )

    adapter = OpenTargetsAdapter(transport_factory=lambda: httpx.MockTransport(handler))
    items = await adapter.search(query="type 2 diabetes mechanisms", max_results=1, timeout_seconds=2)

    assert len(seen_requests) == 2
    assert items[0].source_type == "open_targets"
    assert items[0].source_name == "Open Targets Platform"
    assert items[0].external_id == "ENSG00000132170:EFO_0001360"
    assert "PPARG" in items[0].title
    assert "0.910" in (items[0].abstract_or_summary or "")
    assert "genetic_association=0.80" in (items[0].abstract_or_summary or "")
    assert items[0].evidence_tier == "mechanism_evidence"
    assert items[0].species_context == "mixed"


@pytest.mark.asyncio
async def test_monarch_adapter_normalizes_cross_species_associations() -> None:
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if "/search" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "MONDO:0005148",
                            "category": "biolink:Disease",
                            "name": "type 2 diabetes mellitus",
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "uuid:1",
                        "category": "biolink:GenotypeToPhenotypicFeatureAssociation",
                        "subject": "MGI:123",
                        "subject_label": "db/db mouse genotype",
                        "subject_taxon_label": "Mus musculus",
                        "predicate": "biolink:has_phenotype",
                        "object": "MONDO:0005148",
                        "object_label": "type 2 diabetes mellitus",
                        "primary_knowledge_source": "infores:mgi",
                    }
                ]
            },
        )

    adapter = MonarchAdapter(transport_factory=lambda: httpx.MockTransport(handler))
    items = await adapter.search(query="type 2 diabetes mouse", max_results=1, timeout_seconds=2)

    assert len(seen_requests) >= 2
    assert items[0].source_type == "monarch"
    assert items[0].source_name == "Monarch Initiative"
    assert items[0].evidence_tier == "animal_model_evidence"
    assert items[0].species_context == "mouse"
    assert "not direct human clinical proof" in (items[0].translation_limitation or "")


@pytest.mark.asyncio
async def test_mgi_adapter_normalizes_mousemine_results() -> None:
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": 123,
                        "type": "Publication",
                        "fields": {
                            "title": "Diabetic neuropathy in db/db mice",
                            "pubMedId": "6991317",
                            "mgiJnum": "J:6323",
                            "journal": "Diabetes",
                            "year": 1980,
                            "firstAuthor": "Robertson DM",
                        },
                    }
                ]
            },
        )

    adapter = MGIAdapter(transport_factory=lambda: httpx.MockTransport(handler))
    items = await adapter.search(query="diabetic neuropathy", max_results=1, timeout_seconds=2)

    assert "mouse+model" in str(seen_requests[0].url)
    assert items[0].source_type == "mgi"
    assert items[0].source_name == "MGI / MouseMine"
    assert items[0].external_id == "J:6323"
    assert items[0].species_context == "mouse"
    assert items[0].evidence_tier in {"animal_model_evidence", "mechanism_evidence"}


@pytest.mark.asyncio
async def test_imaging_dataset_registry_returns_retinal_reuse_opportunities() -> None:
    adapter = ImagingDatasetRegistryAdapter()

    items = await adapter.search(
        query="diabetic retinopathy retinal imaging validation",
        max_results=2,
        timeout_seconds=2,
    )

    assert items[0].source_type == "imaging_dataset_registry"
    assert items[0].evidence_tier == "imaging_dataset_evidence"
    assert items[0].imaging_source_type == "retinal_dataset"
    assert items[0].species_context == "human"
    assert "research resources" in (items[0].translation_limitation or "")
    assert items[0].dataset_reuse_opportunity
    assert items[0].license_notes


@pytest.mark.asyncio
async def test_bioimage_archive_adapter_normalizes_biological_imaging_studies() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "hits": [
                    {
                        "accession": "S-BIAD123",
                        "title": "Mouse pancreatic islet fluorescence microscopy",
                        "description": "Confocal microscopy of mouse beta-cell tissue sections.",
                    }
                ]
            },
        )

    adapter = BioImageArchiveAdapter(transport_factory=lambda: httpx.MockTransport(handler))
    items = await adapter.search(query="diabetes islet microscopy", max_results=1, timeout_seconds=2)

    assert items[0].source_type == "bioimage_archive"
    assert items[0].evidence_tier == "imaging_dataset_evidence"
    assert items[0].imaging_source_type in {
        "animal_imaging_dataset",
        "histology_dataset",
        "microscopy_dataset",
    }
    assert items[0].species_context == "mouse"
    assert "not diagnostic tools" in (items[0].translation_limitation or "")


@pytest.mark.asyncio
async def test_idr_adapter_normalizes_image_metadata_as_dataset_discovery() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": {
                    "results": [
                        {
                            "id": 42,
                            "key_values": [
                                {"name": "Study Title", "value": "Human cell insulin imaging screen"},
                                {"name": "Organism", "value": "Homo sapiens"},
                                {"name": "Imaging Method", "value": "fluorescence microscopy"},
                            ],
                        }
                    ]
                }
            },
        )

    adapter = IDRAdapter(transport_factory=lambda: httpx.MockTransport(handler))
    items = await adapter.search(query="insulin cell imaging", max_results=1, timeout_seconds=2)

    assert items[0].source_type == "idr"
    assert items[0].evidence_tier == "imaging_dataset_evidence"
    assert items[0].imaging_source_type == "microscopy_dataset"
    assert items[0].dataset_reuse_opportunity


@pytest.mark.asyncio
async def test_tool_failure_is_captured_safely() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="temporary failure")

    adapter = SemanticScholarAdapter(transport_factory=lambda: httpx.MockTransport(handler))
    toolset = ExternalEvidenceToolset(
        adapters=[adapter],
        timeout_seconds=2,
        max_results_by_source={"semantic_scholar": 1},
    )

    results = await toolset.search_all("diabetes")

    assert results[0].error is not None
    assert results[0].items == []
    assert evidence_status_for_results(results) == "no_external_evidence_found"
