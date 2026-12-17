"""Persistence operations for versioned Silver documents."""

from __future__ import annotations

from dataclasses import dataclass

from psycopg import Connection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from src.models import PreparedDocument


@dataclass(frozen=True, slots=True)
class SilverPublicationResult:
    """Describe a newly published document version."""

    document_id: int
    version: int
    is_current: bool


class SilverRepository:
    """Manage validated and versioned documents.

    Publication requires a transaction and serialized access.
    """

    def __init__(
        self,
        connection: Connection[DictRow],
    ) -> None:
        """Initialize the repository with a database connection."""
        self._connection = connection

    def insert_version(
        self,
        raw_document_id: int,
        document: PreparedDocument,
    ) -> SilverPublicationResult:
        """Insert a new document version.

        Older versions remain stored. A delayed historical
        import does not replace a newer current version.
        """
        state = self._connection.execute(
            """
            SELECT
                COALESCE(MAX(version), 0) AS max_version,
                MAX(raw_document_id)
                    FILTER (WHERE is_current) AS current_raw_id
            FROM silver.documents
            WHERE tenant_id = %s
              AND document_key = %s
            """,
            (
                document.tenant_id,
                document.document_key,
            ),
        ).fetchone()

        if state is None:
            raise RuntimeError("Unable to determine version state")

        version = state["max_version"] + 1
        current_raw_id = state["current_raw_id"]

        is_current = (
            current_raw_id is None
            or raw_document_id > current_raw_id
        )

        if is_current:
            self._connection.execute(
                """
                UPDATE silver.documents
                SET is_current = FALSE
                WHERE tenant_id = %s
                  AND document_key = %s
                  AND is_current = TRUE
                """,
                (
                    document.tenant_id,
                    document.document_key,
                ),
            )

        row = self._connection.execute(
            """
            INSERT INTO silver.documents (
                raw_document_id,
                tenant_id,
                document_key,
                version,
                title,
                is_current,
                metadata
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                raw_document_id,
                document.tenant_id,
                document.document_key,
                version,
                document.title,
                is_current,
                Jsonb(document.metadata),
            ),
        ).fetchone()

        if row is None:
            raise RuntimeError("Silver publication failed")

        return SilverPublicationResult(
            document_id=row["id"],
            version=version,
            is_current=is_current,
        )