
"""PostgreSQL retrieval operations for published document chunks."""

from __future__ import annotations

import re

from pgvector import Vector
from psycopg import Connection
from psycopg.rows import DictRow

from src.embeddings.hash_provider import EMBEDDING_MODEL, embed_text


class RetrievalRepository:
    """Retrieve searchable chunks from published documents."""

    _SELECT_FIELDS = """
        c.id AS chunk_id,
        d.id AS document_id,
        d.document_key,
        d.version,
        d.metadata->>'doc_id' AS doc_id,
        d.metadata->>'produkt' AS produkt,
        d.metadata->>'stand_datum' AS stand_datum,
        c.section,
        c.text,
        c.embedding_model,
        r.id AS raw_document_id,
        r.source_name,
        r.source_path,
        r.content_hash
    """

    _JOINS = """
        FROM gold.chunks c
        JOIN silver.documents d
            ON d.id = c.document_id
        JOIN bronze.raw_documents r
            ON r.id = d.raw_document_id
    """

    _FILTERS = """
        d.is_current = TRUE
        AND d.tenant_id = %s
        AND jsonb_typeof(
            d.metadata->'allowed_groups'
        ) = 'array'
        AND NOT jsonb_path_exists(
            d.metadata->'allowed_groups',
            '$[*] ? (@.type() != "string")'
        )
        AND (
            d.metadata->'allowed_groups' = '[]'::jsonb
            OR d.metadata->'allowed_groups'
                ?| %s::text[]
        )
        AND (
            %s::text IS NULL
            OR d.metadata->>'produkt' = %s
        )
    """

    def __init__(
        self,
        connection: Connection[DictRow],
    ) -> None:
        """Initialize the repository with a database connection."""
        self._connection = connection

    def search_fts(
        self,
        query: str,
        tenant_id: str,
        user_groups: list[str],
        produkt: str | None = None,
        limit: int = 5,
    ) -> list[DictRow]:
        """Retrieve chunks using PostgreSQL full-text search.

        Apply metadata filters before ranking matching chunks.

        Args:
            query: User search query.
            tenant_id: Tenant identifier.
            user_groups: Groups associated with the request.
            produkt: Optional product metadata filter.
            limit: Maximum number of returned chunks.

        Returns:
            Ranked chunks with full-text scores and source information.
        """
        if limit < 1:
            raise ValueError("Limit must be greater than zero")

        tokens = re.findall(
            r"[A-Za-zÄÖÜäöüß0-9]{3,}",
            query.lower(),
        )

        if not tokens:
            return []

        search_query = " | ".join(dict.fromkeys(tokens))

        sql = f"""
            WITH query_input AS (
                SELECT to_tsquery('simple', %s) AS query
            )
            SELECT
                {self._SELECT_FIELDS},
                ts_rank(
                    c.search_vector,
                    q.query
                ) AS fts_score
            {self._JOINS}
            CROSS JOIN query_input q
            WHERE
                {self._FILTERS}
                AND c.search_vector @@ q.query
            ORDER BY fts_score DESC, c.id
            LIMIT %s
        """

        parameters = (
            search_query,
            tenant_id,
            user_groups,
            produkt,
            produkt,
            limit,
        )

        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchall()

    def search_vector(
        self,
        query: str,
        tenant_id: str,
        user_groups: list[str],
        produkt: str | None = None,
        limit: int = 5,
        min_similarity: float = 0.0,
    ) -> list[DictRow]:
        """Retrieve chunks using exact cosine similarity.

        Generate a query embedding with the same provider used
        during document processing. Filter incompatible models
        and apply metadata constraints before selecting results.

        Args:
            query: User search query.
            tenant_id: Tenant identifier.
            user_groups: Groups associated with the request.
            produkt: Optional product metadata filter.
            limit: Maximum number of returned chunks.
            min_similarity: Minimum accepted cosine similarity.

        Returns:
            Ranked chunks with vector scores and source information.
            An empty list if no valid query embedding can be generated.
        """
        if limit < 1:
            raise ValueError("Limit must be greater than zero")

        if not -1.0 <= min_similarity <= 1.0:
            raise ValueError(
                "Minimum similarity must be between -1 and 1"
            )

        try:
            query_embedding = Vector(list(embed_text(query)))
        except ValueError:
            return []

        sql = f"""
            WITH query_input AS (
                SELECT %s::vector AS embedding
            ),
            scored_chunks AS (
                SELECT
                    {self._SELECT_FIELDS},
                    1 - (
                        c.embedding <=> q.embedding
                    ) AS vector_score
                {self._JOINS}
                CROSS JOIN query_input q
                WHERE
                    {self._FILTERS}
                    AND c.embedding_model = %s
            )
            SELECT *
            FROM scored_chunks
            WHERE vector_score >= %s
            ORDER BY vector_score DESC, chunk_id
            LIMIT %s
        """

        parameters = (
            query_embedding,
            tenant_id,
            user_groups,
            produkt,
            produkt,
            EMBEDDING_MODEL,
            min_similarity,
            limit,
        )

        with self._connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchall()
