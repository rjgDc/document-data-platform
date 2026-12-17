"""Persistence operations for the Bronze data layer."""

from __future__ import annotations

from dataclasses import dataclass

from psycopg import Connection
from psycopg.rows import DictRow

from src.models import RawDocument


@dataclass(frozen=True, slots=True)
class BronzeLoadResult:
    """Describe the result of a Bronze load operation."""

    raw_document_id: int
    source_path: str
    inserted: bool
    processing_status: str


class BronzeRepository:
    """Persist raw documents without overwriting existing data.

    Transaction boundaries are controlled by the caller.
    """

    def __init__(
        self,
        connection: Connection[DictRow],
    ) -> None:
        """Initialize the repository with a database connection."""
        self._connection = connection

    def insert_or_get(
        self,
        document: RawDocument,
    ) -> BronzeLoadResult:
        """Insert a raw document or return its existing record.

        Documents are deduplicated by tenant, source name,
        relative source path and content hash.

        Args:
            document: Extracted raw document.

        Returns:
            Identifier, insertion state and processing status.

        Raises:
            RuntimeError: If an existing record cannot be found
                after a uniqueness conflict.
        """
        content_hash = document.content_hash

        row = self._connection.execute(
            """
            INSERT INTO bronze.raw_documents (
                tenant_id,
                source_name,
                source_path,
                raw_content,
                content_hash,
                file_format,
                file_size
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT ON CONSTRAINT uq_raw_document_content
            DO NOTHING
            RETURNING id, processing_status
            """,
            (
                document.tenant_id,
                document.source_name,
                document.source_path,
                document.raw_content,
                content_hash,
                document.file_format,
                document.file_size,
            ),
        ).fetchone()

        inserted = row is not None

        if row is None:
            row = self._connection.execute(
                """
                SELECT id, processing_status
                FROM bronze.raw_documents
                WHERE tenant_id = %s
                  AND source_name = %s
                  AND source_path = %s
                  AND content_hash = %s
                """,
                (
                    document.tenant_id,
                    document.source_name,
                    document.source_path,
                    content_hash,
                ),
            ).fetchone()

        if row is None:
            raise RuntimeError(
                "Raw document missing after uniqueness conflict"
            )

        return BronzeLoadResult(
            raw_document_id=row["id"],
            source_path=document.source_path,
            inserted=inserted,
            processing_status=row["processing_status"],
        )

    def get_document(
        self,
        raw_document_id: int,
    ) -> RawDocument:
        """Read an original document from persistent Bronze storage."""
        row = self._connection.execute(
            """
            SELECT
                tenant_id,
                source_name,
                source_path,
                raw_content,
                file_format
            FROM bronze.raw_documents
            WHERE id = %s
            """,
            (raw_document_id,),
        ).fetchone()

        if row is None:
            raise ValueError(
                f"Raw document not found: {raw_document_id}"
            )

        return RawDocument(
            tenant_id=row["tenant_id"],
            source_name=row["source_name"],
            source_path=row["source_path"],
            raw_content=bytes(row["raw_content"]),
            file_format=row["file_format"],
        )

    def list_pending_ids(
        self,
        *,
        tenant_id: str,
        source_name: str,
    ) -> list[int]:
        """Return unprocessed or retryable document identifiers.

        Abandoned processing states can be retried after the
        exclusive publication lock has been acquired.
        """
        rows = self._connection.execute(
            """
            SELECT id
            FROM bronze.raw_documents
            WHERE tenant_id = %s
              AND source_name = %s
              AND processing_status IN (
                  'pending',
                  'processing',
                  'failed'
              )
            ORDER BY id
            """,
            (tenant_id, source_name),
        ).fetchall()

        return [row["id"] for row in rows]

    def set_status(
        self,
        raw_document_id: int,
        status: str,
        error_message: str | None = None,
    ) -> None:
        """Update processing state without changing source content."""
        row = self._connection.execute(
            """
            UPDATE bronze.raw_documents
            SET
                processing_status = %s,
                processed_at = CASE
                    WHEN %s IN ('completed', 'failed')
                    THEN CURRENT_TIMESTAMP
                    ELSE NULL
                END,
                error_message = %s
            WHERE id = %s
            RETURNING id
            """,
            (
                status,
                status,
                error_message,
                raw_document_id,
            ),
        ).fetchone()

        if row is None:
            raise ValueError(
                f"Raw document not found: {raw_document_id}"
            )