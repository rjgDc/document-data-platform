
"""Provide extractive answers with traceable document evidence."""

from __future__ import annotations

import re
from typing import Any, Literal

from src.retrieval.service import RetrievalService


ResponseMode = Literal["short", "detailed"]


class AnswerService:
    """Build document-based answers from retrieved evidence.

    Apply lexical relevance checks before selecting original
    text passages. This service does not perform semantic
    reasoning or generate new factual statements.
    """

    _STOP_WORDS = frozenset({
        "aber", "auch", "das", "dass", "dem", "den",
        "der", "des", "die", "ein", "eine", "einer",
        "eines", "für", "ist", "mit", "oder",
        "sind", "und", "von", "was", "welche", "wie",
        "wird", "werden", "zum", "zur",
        "ihr", "vor", "nach", "aus", "bei",
        "gibt", "kann", "können", "man", "euch",
        "the", "and", "are", "for", "what", "which",
        "with", "when", "how", "should", "would",
        "could", "does", "from",
    })

    def __init__(
        self,
        retrieval_service: RetrievalService,
        min_query_coverage: float = 0.5,
        min_prefix_length: int = 5,
    ) -> None:
        """Initialize retrieval and lexical relevance settings.

        Args:
            retrieval_service: Hybrid retrieval dependency.
            min_query_coverage: Minimum fraction of matched
                query tokens required for accepting a chunk.
            min_prefix_length: Minimum token length for
                approximate prefix matching.
        """
        if not 0.0 < min_query_coverage <= 1.0:
            raise ValueError(
                "min_query_coverage must be in (0, 1]"
            )

        if min_prefix_length < 3:
            raise ValueError(
                "min_prefix_length must be at least 3"
            )

        self._retrieval_service = retrieval_service
        self._min_query_coverage = min_query_coverage
        self._min_prefix_length = min_prefix_length

    @classmethod
    def _tokenize(cls, text: str) -> set[str]:
        """Extract normalized keywords from text."""
        tokens = re.findall(
            r"[^\W_]{3,}",
            text.casefold(),
        )

        return set(tokens) - cls._STOP_WORDS

    def _match_tokens(
        self,
        query_tokens: set[str],
        text_tokens: set[str],
    ) -> set[str]:
        """Find query tokens with exact or prefix matches.

        Prefix matching is a lexical approximation and does
        not establish semantic equivalence.
        """
        matched = query_tokens & text_tokens

        for query_token in query_tokens - matched:
            if len(query_token) < self._min_prefix_length:
                continue

            for text_token in text_tokens:
                if text_token.startswith(query_token):
                    matched.add(query_token)
                    break

        return matched

    def _calculate_coverage(
        self,
        query_tokens: set[str],
        text_tokens: set[str],
    ) -> float:
        """Calculate the fraction of matched query tokens."""
        if not query_tokens:
            return 0.0

        matched = self._match_tokens(
            query_tokens,
            text_tokens,
        )

        return len(matched) / len(query_tokens)

    def _select_passage(
        self,
        query: str,
        text: str,
    ) -> str | None:
        """Select relevant sentences from an eligible chunk.

        Reject chunks below the configured coverage threshold.
        Preserve sentence order and include additional sentences
        when they contribute previously unmatched query tokens.
        """
        query_tokens = self._tokenize(query)

        if not query_tokens:
            return None

        chunk_tokens = self._tokenize(text)

        coverage = self._calculate_coverage(
            query_tokens,
            chunk_tokens,
        )

        if coverage < self._min_query_coverage:
            return None

        sentences = re.split(
            r"(?<=[.!?])\s+|\n+",
            text.strip(),
        )

        candidates = []

        for index, sentence in enumerate(sentences):
            sentence = sentence.strip()

            if not sentence:
                continue

            matched = self._match_tokens(
                query_tokens,
                self._tokenize(sentence),
            )

            if matched:
                candidates.append(
                    (index, sentence, matched)
                )

        candidates.sort(
            key=lambda item: (-len(item[2]), item[0])
        )

        selected = []
        covered_tokens: set[str] = set()

        for index, sentence, matched in candidates:
            new_tokens = matched - covered_tokens

            if new_tokens:
                selected.append((index, sentence))
                covered_tokens.update(matched)

        if not selected:
            return None

        selected.sort(key=lambda item: item[0])

        return " ".join(
            sentence for _, sentence in selected
        )

    def answer(
        self,
        query: str,
        tenant_id: str,
        user_groups: list[str],
        produkt: str | None = None,
        response_mode: ResponseMode = "detailed",
        limit: int = 5,
    ) -> dict[str, Any]:
        """Retrieve evidence and construct an extractive response.

        Args:
            query: User question.
            tenant_id: Tenant identifier.
            user_groups: Groups associated with the request.
            produkt: Optional product metadata filter.
            response_mode: Short or detailed response format.
            limit: Maximum number of retrieved chunks.

        Returns:
            Extractive answer with sources or an abstention response.
        """
        if response_mode not in ("short", "detailed"):
            raise ValueError("Invalid response mode")

        hits = self._retrieval_service.search_hybrid(
            query=query,
            tenant_id=tenant_id,
            user_groups=user_groups,
            produkt=produkt,
            limit=limit,
        )

        selected_hit = None
        selected_passage = None

        for hit in hits:
            passage = self._select_passage(
                query=query,
                text=hit["text"],
            )

            if passage:
                selected_hit = hit
                selected_passage = passage
                break

        if selected_hit is None:
            return {
                "status": "abstained",
                "answer": (
                    "No sufficient evidence found "
                    "in the available documents."
                ),
                "response_mode": response_mode,
                "sources": [],
                "evidence": [],
            }

        source = {
            "chunk_id": selected_hit["chunk_id"],
            "document_key": selected_hit["document_key"],
            "version": selected_hit["version"],
            "source_path": selected_hit["source_path"],
            "section": selected_hit["section"],
        }

        return {
            "status": "answered",
            "answer": selected_passage,
            "response_mode": response_mode,
            "sources": [source],
            "evidence": (
                [dict(selected_hit)]
                if response_mode == "detailed"
                else []
            ),
        }
