
"""Regression tests for lexical answer relevance."""

from unittest.mock import Mock

import pytest

from src.answering.service import AnswerService
from src.retrieval.service import RetrievalService


@pytest.fixture
def retrieval():
    """Provide an isolated retrieval dependency."""
    return Mock(spec=RetrievalService)


@pytest.fixture
def service(retrieval):
    """Provide an answer service with default settings."""
    return AnswerService(retrieval)


def test_low_coverage_rejected(service):
    """Reject passages with insufficient query coverage."""
    passage = service._select_passage(
        query="Satellite navigation calibration",
        text="Sensor calibration is required every month.",
    )

    assert passage is None


def test_single_word_query(service):
    """Allow relevant queries containing only one keyword."""
    passage = service._select_passage(
        query="Maintenance",
        text="Maintenance is required every month.",
    )

    assert passage == (
        "Maintenance is required every month."
    )


def test_compound_word_matching(service):
    """Recognize sufficiently long query prefixes."""
    passage = service._select_passage(
        query="Batterie",
        text="Der Batteriewechsel erfolgt jährlich.",
    )

    assert passage == (
        "Der Batteriewechsel erfolgt jährlich."
    )


def test_short_prefix_rejected(service):
    """Prevent approximate matches for short tokens."""
    matched = service._match_tokens(
        query_tokens={"car"},
        text_tokens={"carbon"},
    )

    assert matched == set()


def test_exact_short_token_allowed(service):
    """Allow exact matches regardless of prefix length."""
    matched = service._match_tokens(
        query_tokens={"car"},
        text_tokens={"car"},
    )

    assert matched == {"car"}


def test_multiple_sentence_selection(service):
    """Combine sentences covering different query tokens."""
    passage = service._select_passage(
        query="Sensor calibration",
        text=(
            "The sensor measures temperature. "
            "Calibration is required every month."
        ),
    )

    assert passage == (
        "The sensor measures temperature. "
        "Calibration is required every month."
    )


def test_original_sentence_order(service):
    """Preserve document order after relevance sorting."""
    passage = service._select_passage(
        query="Sensor calibration temperature",
        text=(
            "The sensor is installed. "
            "Temperature calibration is required."
        ),
    )

    assert passage == (
        "The sensor is installed. "
        "Temperature calibration is required."
    )


def test_unrelated_sentence_excluded(service):
    """Exclude sentences without matching query tokens."""
    passage = service._select_passage(
        query="Sensor calibration",
        text=(
            "The sensor measures temperature. "
            "The building has three floors. "
            "Calibration is required every month."
        ),
    )

    assert passage == (
        "The sensor measures temperature. "
        "Calibration is required every month."
    )


@pytest.mark.parametrize(
    "threshold, expected",
    [
        (0.5, "Sensor calibration is required."),
        (0.75, None),
    ],
)
def test_configurable_coverage(
    retrieval,
    threshold,
    expected,
):
    """Apply the configured relevance threshold."""
    service = AnswerService(
        retrieval,
        min_query_coverage=threshold,
    )

    passage = service._select_passage(
        query="Sensor calibration pressure voltage",
        text="Sensor calibration is required.",
    )

    assert passage == expected


def test_empty_query(service):
    """Reject queries without usable keywords."""
    assert service._select_passage(
        query="",
        text="Maintenance is required.",
    ) is None


@pytest.mark.parametrize(
    "threshold",
    [0.0, -0.1, 1.1],
)
def test_invalid_coverage(retrieval, threshold):
    """Reject invalid coverage thresholds."""
    with pytest.raises(ValueError):
        AnswerService(
            retrieval,
            min_query_coverage=threshold,
        )


@pytest.mark.parametrize(
    "prefix_length",
    [0, 1, 2],
)
def test_invalid_prefix_length(
    retrieval,
    prefix_length,
):
    """Reject invalid minimum prefix lengths."""
    with pytest.raises(ValueError):
        AnswerService(
            retrieval,
            min_prefix_length=prefix_length,
        )
