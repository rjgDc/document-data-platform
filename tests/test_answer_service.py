"""Unit tests for evidence-based extractive answering."""

from unittest.mock import Mock

import pytest

from src.answering.service import AnswerService
from src.retrieval.service import RetrievalService


@pytest.fixture
def retrieval():
    """Provide a mocked retrieval service."""

    mock = Mock(spec=RetrievalService)
    mock.search_hybrid.return_value = []

    return mock


@pytest.fixture
def service(retrieval):
    """Provide an answer service with a mocked dependency."""

    return AnswerService(retrieval)


@pytest.fixture
def evidence():
    """Provide a representative retrieval result."""

    return {
        "chunk_id": 1,
        "document_id": 1,
        "raw_document_id": 1,
        "document_key": "equipment_manual",
        "version": 2,
        "source_path": "equipment.md",
        "section": "Maintenance",
        "text": (
            "Inspect equipment every week. "
            "Replace filters every six months."
        ),
        "embedding_model": "hash:64",
        "fts_score": 0.5,
        "vector_score": 0.8,
        "fts_rank": 1,
        "vector_rank": 1,
        "rrf_score": 2 / 61,
    }


def ask(service, **kwargs):
    """Execute answering with default test parameters."""

    parameters = {
        "query": "When should equipment be inspected?",
        "tenant_id": "test-tenant",
        "user_groups": ["technicians"],
    }

    parameters.update(kwargs)

    return service.answer(**parameters)


def test_detailed_answer(
    service,
    retrieval,
    evidence,
) -> None:
    """Return an extracted answer with complete evidence."""

    retrieval.search_hybrid.return_value = [evidence]

    result = ask(service, response_mode="detailed")

    assert result["status"] == "answered"
    assert result["response_mode"] == "detailed"
    assert result["answer"] == "Inspect equipment every week."
    assert len(result["sources"]) == 1
    assert result["evidence"] == [evidence]


def test_short_answer(
    service,
    retrieval,
    evidence,
) -> None:
    """Return a short answer without detailed evidence."""

    retrieval.search_hybrid.return_value = [evidence]

    result = ask(service, response_mode="short")

    assert result["status"] == "answered"
    assert result["response_mode"] == "short"
    assert result["answer"] == "Inspect equipment every week."
    assert len(result["sources"]) == 1
    assert result["evidence"] == []


def test_source_reference(
    service,
    retrieval,
    evidence,
) -> None:
    """Preserve the source reference and document version."""

    retrieval.search_hybrid.return_value = [evidence]

    result = ask(service)

    assert result["sources"] == [
        {
            "chunk_id": 1,
            "document_key": "equipment_manual",
            "version": 2,
            "source_path": "equipment.md",
            "section": "Maintenance",
        }
    ]


def test_sentence_selection(
    service,
    retrieval,
    evidence,
) -> None:
    """Select the sentence most relevant to the question."""

    retrieval.search_hybrid.return_value = [evidence]

    result = ask(
        service,
        query="When should filters be replaced?",
    )

    assert result["status"] == "answered"
    assert result["answer"] == (
        "Replace filters every six months."
    )


@pytest.mark.parametrize(
    "response_mode",
    ["short", "detailed"],
)
def test_abstention_without_results(
    service,
    response_mode,
) -> None:
    """Abstain when retrieval provides no evidence."""

    result = ask(
        service,
        response_mode=response_mode,
    )

    assert result["status"] == "abstained"
    assert result["sources"] == []
    assert result["evidence"] == []


def test_abstention_with_irrelevant_results(
    service,
    retrieval,
    evidence,
) -> None:
    """Abstain when retrieved text has no lexical relevance."""

    retrieval.search_hybrid.return_value = [evidence]

    result = ask(
        service,
        query="Quantum physics",
    )

    assert result["status"] == "abstained"
    assert result["sources"] == []
    assert result["evidence"] == []


def test_fallback_to_relevant_result(
    service,
    retrieval,
    evidence,
) -> None:
    """Skip irrelevant evidence and select a relevant result."""

    irrelevant = {
        **evidence,
        "chunk_id": 2,
        "text": "Quantum physics describes particles.",
    }

    retrieval.search_hybrid.return_value = [
        irrelevant,
        evidence,
    ]

    result = ask(service)

    assert result["status"] == "answered"
    assert result["sources"][0]["chunk_id"] == 1


def test_filter_forwarding(
    service,
    retrieval,
) -> None:
    """Forward request parameters to hybrid retrieval."""

    ask(
        service,
        produkt="equipment",
        limit=3,
    )

    retrieval.search_hybrid.assert_called_once_with(
        query="When should equipment be inspected?",
        tenant_id="test-tenant",
        user_groups=["technicians"],
        produkt="equipment",
        limit=3,
    )


def test_invalid_response_mode(service) -> None:
    """Reject unsupported response modes."""

    with pytest.raises(ValueError):
        ask(service, response_mode="invalid")