
"""Orchestrate document retrieval and reciprocal rank fusion."""

from __future__ import annotations

from psycopg.rows import DictRow

from src.database.retrieval_repository import RetrievalRepository


class RetrievalService:
    """Combine lexical and vector-based document retrieval."""

    def __init__(
        self,
        repository: RetrievalRepository,
        rrf_k: int = 60,
        min_similarity: float = 0.22,
    ) -> None:
        """Initialize retrieval configuration and dependencies.

        Args:
            repository: Repository providing retrieval operations.
            rrf_k: Reciprocal rank fusion constant.
            min_similarity: Minimum vector similarity.
        """
        if rrf_k < 1:
            raise ValueError("RRF constant must be greater than zero")

        if not -1.0 <= min_similarity <= 1.0:
            raise ValueError(
                "Minimum similarity must be between -1 and 1"
            )

        self._repository = repository
        self._rrf_k = rrf_k
        self._min_similarity = min_similarity

    def search_hybrid(
        self,
        query: str,
        tenant_id: str,
        user_groups: list[str],
        produkt: str | None = None,
        limit: int = 5,
        candidate_limit: int = 20,
    ) -> list[DictRow]:
        """Retrieve and combine lexical and vector search results.

        Args:
            query: User search query.
            tenant_id: Tenant identifier.
            user_groups: Groups associated with the request.
            produkt: Optional product metadata filter.
            limit: Maximum number of final results.
            candidate_limit: Maximum candidates per search method.

        Returns:
            Chunks ranked by reciprocal rank fusion.
        """
        if limit < 1:
            raise ValueError("Limit must be greater than zero")

        if candidate_limit < limit:
            raise ValueError(
                "Candidate limit must be at least the result limit"
            )

        if not query.strip():
            return []

        fts_hits = self._repository.search_fts(
            query=query,
            tenant_id=tenant_id,
            user_groups=user_groups,
            produkt=produkt,
            limit=candidate_limit,
        )

        vector_hits = self._repository.search_vector(
            query=query,
            tenant_id=tenant_id,
            user_groups=user_groups,
            produkt=produkt,
            limit=candidate_limit,
            min_similarity=self._min_similarity,
        )

        return self._fuse_results(
            fts_hits=fts_hits,
            vector_hits=vector_hits,
            limit=limit,
        )

    def _fuse_results(
        self,
        fts_hits: list[DictRow],
        vector_hits: list[DictRow],
        limit: int,
    ) -> list[DictRow]:
        """Merge ranked result lists using reciprocal rank fusion.

        Preserve source information, individual retrieval scores
        and rank positions. Identify duplicate hits by chunk ID.
        """
        merged: dict[int, DictRow] = {}

        for method, hits in (
            ("fts", fts_hits),
            ("vector", vector_hits),
        ):
            for rank, hit in enumerate(hits, start=1):
                chunk_id = hit["chunk_id"]

                if chunk_id not in merged:
                    merged[chunk_id] = {
                        **hit,
                        "fts_score": None,
                        "vector_score": None,
                        "fts_rank": None,
                        "vector_rank": None,
                        "rrf_score": 0.0,
                    }

                result = merged[chunk_id]

                result[f"{method}_score"] = hit[
                    f"{method}_score"
                ]

                result[f"{method}_rank"] = rank

                result["rrf_score"] += (
                    1.0 / (self._rrf_k + rank)
                )

        ranked_results = sorted(
            merged.values(),
            key=lambda hit: (
                -hit["rrf_score"],
                hit["chunk_id"],
            ),
        )

        return ranked_results[:limit]
