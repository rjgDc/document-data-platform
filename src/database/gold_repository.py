"""Persistence operations for searchable Gold chunks."""

from __future__ import annotations

from pgvector import Vector
from psycopg import Connection
from psycopg.rows import DictRow

from src.models import PreparedChunk


class GoldRepository:
    """Store prepared document chunks and embeddings."""

    def __init__(
        self,
        connection: Connection[DictRow],
    ) -> None:
        """Initialize the repository with a database connection."""
        self._connection = connection

    def insert_chunks(
        self,
        document_id: int,
        chunks: tuple[PreparedChunk, ...],
    ) -> int:
        """Insert all chunks belonging to a Silver document.

        The caller controls the publication transaction.

        Returns:
            Number of inserted chunks.

        Raises:
            ValueError: If no chunks are provided.
        """
        if not chunks:
            raise ValueError(
                "Cannot publish a document without chunks"
            )

        parameters = [
            (
                document_id,
                chunk.chunk_index,
                chunk.section,
                chunk.text,
                Vector(list(chunk.embedding)),
                chunk.embedding_model,
            )
            for chunk in chunks
        ]

        with self._connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO gold.chunks (
                    document_id,
                    chunk_index,
                    section,
                    text,
                    embedding,
                    embedding_model
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                parameters,
            )

        return len(parameters)