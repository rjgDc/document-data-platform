"""Unit tests for hybrid retrieval and reciprocal rank fusion."""

from unittest.mock import Mock

import pytest

from src.database.retrieval_repository import RetrievalRepository
from src.retrieval.service import RetrievalService


@pytest.fixture
def repository():
    """Provide a mock repository with empty default results."""

    mock = Mock(spec=RetrievalRepository)

    mock.search_fts.return_value = []
    mock.search_vector.return_value = []

    return mock


@pytest.fixture
def service(repository):
    """Provide a retrieval service with a mocked dependency."""

    return RetrievalService(
        repository,
        rrf_k=60,
        min_similarity=0.22,
    )


def search(service, **kwargs):
    """Execute hybrid retrieval with default test parameters."""

    parameters = {
        "query": "equipment",
        "tenant_id": "test-tenant",
        "user_groups": ["technicians"],
    }

    parameters.update(kwargs)

    return service.search_hybrid(**parameters)


def test_rrf_score_and_deduplication(
    service,
    repository,
) -> None:
    """Merge matching chunks and calculate their combined RRF score."""

    repository.search_fts.return_value = [
        {"chunk_id": 1, "fts_score": 0.5},
    ]

    repository.search_vector.return_value = [
        {"chunk_id": 1, "vector_score": 0.8},
    ]

    hits = search(service)

    assert len(hits) == 1

    hit = hits[0]

    assert hit["chunk_id"] == 1
    assert hit["fts_rank"] == 1
    assert hit["vector_rank"] == 1
    assert hit["fts_score"] == 0.5
    assert hit["vector_score"] == 0.8

    assert hit["rrf_score"] == pytest.approx(
        2 / 61
    )


def test_rrf_ranking(service, repository) -> None:
    """Rank combined evidence above a single retrieval result."""

    repository.search_fts.return_value = [
        {"chunk_id": 1, "fts_score": 0.9},
        {"chunk_id": 2, "fts_score": 0.3},
    ]

    repository.search_vector.return_value = [
        {"chunk_id": 2, "vector_score": 0.8},
        {"chunk_id": 3, "vector_score": 0.4},
    ]

    hits = search(service)

    assert [hit["chunk_id"] for hit in hits] == [
        2, 1, 3
    ]

    assert hits[0]["rrf_score"] == pytest.approx(
        1 / 62 + 1 / 61
    )

    assert hits[1]["vector_rank"] is None
    assert hits[2]["fts_rank"] is None


def test_deterministic_tie_breaking(
    service,
    repository,
) -> None:
    """Resolve equal RRF scores using ascending chunk IDs."""

    repository.search_fts.return_value = [
        {"chunk_id": 2, "fts_score": 0.9},
        {"chunk_id": 1, "fts_score": 0.5},
    ]

    repository.search_vector.return_value = [
        {"chunk_id": 1, "vector_score": 0.9},
        {"chunk_id": 2, "vector_score": 0.5},
    ]

    hits = search(service)

    assert hits[0]["rrf_score"] == pytest.approx(
        hits[1]["rrf_score"]
    )

    assert [hit["chunk_id"] for hit in hits] == [
        1, 2
    ]


def test_result_limit(service, repository) -> None:
    """Restrict the final number of fused results."""

    repository.search_fts.return_value = [
        {"chunk_id": 1, "fts_score": 0.9},
        {"chunk_id": 2, "fts_score": 0.5},
        {"chunk_id": 3, "fts_score": 0.2},
    ]

    hits = search(service, limit=2)

    assert len(hits) == 2

    assert [hit["chunk_id"] for hit in hits] == [
        1, 2
    ]


def test_no_results(service) -> None:
    """Return an empty list when neither method finds evidence."""

    assert search(service) == []


@pytest.mark.parametrize("query", ["", "   "])
def test_empty_query(
    service,
    repository,
    query,
) -> None:
    """Avoid repository calls for empty search queries."""

    assert search(service, query=query) == []

    repository.search_fts.assert_not_called()
    repository.search_vector.assert_not_called()


def test_filter_forwarding(
    service,
    repository,
) -> None:
    """Forward retrieval filters and candidate limits correctly."""

    search(
        service,
        produkt="equipment",
        limit=3,
        candidate_limit=10,
    )

    expected = {
        "query": "equipment",
        "tenant_id": "test-tenant",
        "user_groups": ["technicians"],
        "produkt": "equipment",
        "limit": 10,
    }

    repository.search_fts.assert_called_once_with(
        **expected
    )

    repository.search_vector.assert_called_once_with(
        **expected,
        min_similarity=0.22,
    )


@pytest.mark.parametrize(
    "parameters",
    [
        {"limit": 0},
        {"limit": -1},
        {"limit": 5, "candidate_limit": 2},
    ],
)
def test_invalid_search_parameters(
    service,
    parameters,
) -> None:
    """Reject invalid result and candidate limits."""

    with pytest.raises(ValueError):
        search(service, **parameters)


@pytest.mark.parametrize(
    "parameters",
    [
        {"rrf_k": 0},
        {"min_similarity": 1.1},
        {"min_similarity": -1.1},
    ],
)
def test_invalid_configuration(
    repository,
    parameters,
) -> None:
    """Reject invalid retrieval service configuration."""

    with pytest.raises(ValueError):
        RetrievalService(repository, **parameters)