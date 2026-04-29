from types import SimpleNamespace

from dasman.evidence.status import resolve_evidence_status


def test_resolve_evidence_status_prefers_final_output() -> None:
    assert (
        resolve_evidence_status(output={"evidence_status": "real_external_evidence"})
        == "real_external_evidence"
    )


def test_resolve_evidence_status_from_tool_results() -> None:
    results = [
        SimpleNamespace(items=[{"source_id": "pubmed:1"}], error=None),
        SimpleNamespace(items=[], error="timeout"),
    ]

    assert resolve_evidence_status(tool_results=results) == "partial_external_evidence"
