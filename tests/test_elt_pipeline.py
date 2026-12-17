"""PostgreSQL integration tests for the complete ELT pipeline."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pytest

from psycopg.errors import (
    CheckViolation,
    ForeignKeyViolation,
    UniqueViolation,
)
from psycopg.rows import DictRow

from src.config import DatabaseConfig
from src.database.bronze_repository import (
    BronzeLoadResult,
    BronzeRepository,
)
from src.database.connection import ConnectionManager
from src.database.gold_repository import GoldRepository
from src.models import PreparedChunk
from src.pipeline.bronze import load_bronze
from src.pipeline.elt import (
    PUBLICATION_LOCK_ID,
    PublicationResult,
    publish_pending,
    run_elt,
)


SOURCE_NAME = "elt_integration_test"


@dataclass(frozen=True)
class PipelineScope:
    """Isolate a pipeline integration test by tenant and directory."""

    manager: ConnectionManager
    tenant_id: str
    docs_dir: Path

    def write_document(self, body: str) -> Path:
        """Create or update a valid test document."""
        path = self.docs_dir / "equipment.md"

        content = (
            "---\n"
            "doc_id: equipment_001\n"
            "document_key: equipment_manual\n"
            f"tenant_id: {self.tenant_id}\n"
            "allowed_groups: technicians\n"
            "---\n"
            "# Maintenance\n\n"
            f"{body}\n"
        )

        path.write_bytes(content.encode("utf-8"))

        return path

    def run(
        self,
    ) -> tuple[
        list[BronzeLoadResult],
        list[PublicationResult],
    ]:
        """Execute the complete pipeline for this test tenant."""
        return run_elt(
            self.manager,
            self.docs_dir,
            tenant_id=self.tenant_id,
            source_name=SOURCE_NAME,
        )

    def publish(self) -> list[PublicationResult]:
        """Publish existing Bronze data without reading source files."""
        return publish_pending(
            self.manager,
            tenant_id=self.tenant_id,
            source_name=SOURCE_NAME,
        )

    def read_state(
        self,
    ) -> tuple[list[DictRow], list[DictRow], list[DictRow]]:
        """Read all pipeline records belonging to the test tenant."""
        with self.manager.connect() as connection:

            raw = connection.execute(
                """
                SELECT
                    id,
                    raw_content,
                    processing_status,
                    processed_at,
                    error_message
                FROM bronze.raw_documents
                WHERE tenant_id = %s
                ORDER BY id
                """,
                (self.tenant_id,),
            ).fetchall()

            documents = connection.execute(
                """
                SELECT
                    id,
                    raw_document_id,
                    version,
                    is_current
                FROM silver.documents
                WHERE tenant_id = %s
                ORDER BY version
                """,
                (self.tenant_id,),
            ).fetchall()

            chunks = connection.execute(
                """
                SELECT
                    c.id,
                    c.document_id,
                    c.text,
                    vector_dims(c.embedding) AS dimensions,
                    c.embedding_model,
                    c.search_vector::text AS search_vector
                FROM gold.chunks AS c
                JOIN silver.documents AS d
                    ON c.document_id = d.id
                WHERE d.tenant_id = %s
                ORDER BY c.id
                """,
                (self.tenant_id,),
            ).fetchall()

        return raw, documents, chunks


@pytest.fixture
def scope(tmp_path: Path) -> Iterator[PipelineScope]:
    """Provide an isolated test tenant and remove only its data."""
    manager = ConnectionManager(
        DatabaseConfig.from_env()
    )

    tenant_id = f"test-elt-{uuid4().hex}"

    test_scope = PipelineScope(
        manager=manager,
        tenant_id=tenant_id,
        docs_dir=tmp_path,
    )

    try:
        yield test_scope

    finally:
        with manager.connect() as connection:
            with connection.transaction():

                connection.execute(
                    """
                    DELETE FROM gold.chunks AS c
                    USING silver.documents AS d
                    WHERE c.document_id = d.id
                      AND d.tenant_id = %s
                    """,
                    (tenant_id,),
                )

                connection.execute(
                    """
                    DELETE FROM silver.documents
                    WHERE tenant_id = %s
                    """,
                    (tenant_id,),
                )

                connection.execute(
                    """
                    DELETE FROM bronze.raw_documents
                    WHERE tenant_id = %s
                    """,
                    (tenant_id,),
                )


def test_idempotency_and_versioning(
    scope: PipelineScope,
) -> None:
    """Verify repeated imports, version changes and A-B-A behavior."""
    path = scope.write_document(
        "Inspect equipment every month."
    )

    original = path.read_bytes()

    bronze, published = scope.run()

    assert bronze[0].inserted is True
    assert published[0].status == "completed"
    assert published[0].version == 1

    initial_state = scope.read_state()

    raw, documents, chunks = initial_state

    assert len(raw) == 1
    assert len(documents) == 1
    assert len(chunks) == 1

    assert raw[0]["raw_content"] == original
    assert raw[0]["processing_status"] == "completed"

    assert documents[0]["is_current"] is True
    assert documents[0]["raw_document_id"] == raw[0]["id"]

    assert chunks[0]["document_id"] == documents[0]["id"]
    assert chunks[0]["dimensions"] == 64
    assert chunks[0]["embedding_model"] == "hash:64"
    assert chunks[0]["search_vector"]

    # Re-import unchanged content.

    bronze, published = scope.run()

    assert bronze[0].inserted is False
    assert published == []

    assert scope.read_state() == initial_state

    # Import changed content.

    scope.write_document(
        "Inspect equipment every week."
    )

    bronze, published = scope.run()

    assert bronze[0].inserted is True
    assert published[0].version == 2

    updated_state = scope.read_state()

    raw, documents, chunks = updated_state

    assert len(raw) == 2
    assert len(documents) == 2
    assert len(chunks) == 2

    assert documents[0]["is_current"] is False
    assert documents[1]["is_current"] is True

    assert raw[0]["raw_content"] == original

    # Restore a previously completed historical input.

    path.write_bytes(original)

    bronze, published = scope.run()

    assert bronze[0].inserted is False
    assert published == []

    assert scope.read_state() == updated_state


def test_publication_rollback_and_retry(
    scope: PipelineScope,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Force a Gold constraint violation and retry from Bronze."""
    scope.write_document(
        "Inspect equipment every month."
    )

    _, published = scope.run()

    assert published[0].status == "completed"

    _, original_documents, original_chunks = scope.read_state()

    path = scope.write_document(
        "Inspect equipment every week."
    )

    updated_content = path.read_bytes()

    original_insert = GoldRepository.insert_chunks

    def insert_duplicate_chunks(
        repository: GoldRepository,
        document_id: int,
        chunks: tuple[PreparedChunk, ...],
    ) -> int:
        """Insert duplicate chunks to violate the unique constraint."""
        original_insert(
            repository,
            document_id,
            chunks,
        )

        return original_insert(
            repository,
            document_id,
            chunks,
        )

    with monkeypatch.context() as patch:
        patch.setattr(
            GoldRepository,
            "insert_chunks",
            insert_duplicate_chunks,
        )

        bronze, published = scope.run()

    assert bronze[0].inserted is True
    assert published[0].status == "failed"
    assert "UniqueViolation" in (published[0].error or "")

    raw, documents, chunks = scope.read_state()

    assert len(raw) == 2
    assert raw[1]["processing_status"] == "failed"
    assert raw[1]["raw_content"] == updated_content
    assert raw[1]["error_message"]
    assert raw[1]["processed_at"] is not None

    # Silver and Gold must be exactly as before the failure.

    assert documents == original_documents
    assert chunks == original_chunks
    assert documents[0]["is_current"] is True

    # Remove the temporary source file.
    # Retry must use the persisted Bronze content.

    failed_raw_id = raw[1]["id"]

    path.unlink()

    published = scope.publish()

    assert published[0].status == "completed"
    assert published[0].version == 2
    assert published[0].raw_document_id == failed_raw_id

    raw, documents, chunks = scope.read_state()

    assert len(raw) == 2
    assert len(documents) == 2
    assert len(chunks) == 2

    assert raw[1]["processing_status"] == "completed"
    assert raw[1]["error_message"] is None

    assert documents[0]["is_current"] is False
    assert documents[1]["is_current"] is True


def test_invalid_document_preserved_in_bronze(
    scope: PipelineScope,
) -> None:
    """Reject invalid transformation without losing source bytes."""
    path = scope.docs_dir / "invalid.md"

    original = b"Invalid document without frontmatter."

    path.write_bytes(original)

    bronze, published = scope.run()

    assert bronze[0].inserted is True
    assert published[0].status == "failed"

    raw, documents, chunks = scope.read_state()

    assert len(raw) == 1
    assert raw[0]["raw_content"] == original
    assert raw[0]["processing_status"] == "failed"
    assert raw[0]["error_message"]

    assert documents == []
    assert chunks == []


def test_abandoned_processing_is_retried(
    scope: PipelineScope,
) -> None:
    """Recover a document left in the processing state."""
    scope.write_document(
        "Inspect and clean equipment regularly."
    )

    loaded = load_bronze(
        scope.manager,
        scope.docs_dir,
        tenant_id=scope.tenant_id,
        source_name=SOURCE_NAME,
    )

    raw_document_id = loaded[0].raw_document_id

    with scope.manager.connect() as connection:
        with connection.transaction():

            repository = BronzeRepository(connection)

            repository.set_status(
                raw_document_id,
                "processing",
            )

    published = scope.publish()

    assert published[0].status == "completed"
    assert published[0].raw_document_id == raw_document_id

    raw, documents, chunks = scope.read_state()

    assert raw[0]["processing_status"] == "completed"
    assert len(documents) == 1
    assert len(chunks) == 1


def test_database_constraints(
    scope: PipelineScope,
) -> None:
    """Verify uniqueness, file-size checks and lineage protection."""
    scope.write_document(
        "Inspect equipment every month."
    )

    _, published = scope.run()
    assert published[0].status == "completed"

    scope.write_document(
        "Inspect equipment every week."
    )

    _, published = scope.run()
    assert published[0].status == "completed"

    original_state = scope.read_state()

    raw, _, _ = original_state

    with scope.manager.connect() as connection:

        # A second current version must not be allowed.

        with pytest.raises(UniqueViolation):
            with connection.transaction():

                connection.execute(
                    """
                    UPDATE silver.documents
                    SET is_current = TRUE
                    WHERE tenant_id = %s
                      AND version = 1
                    """,
                    (scope.tenant_id,),
                )

        # File size must match the stored original bytes.

        with pytest.raises(CheckViolation):
            with connection.transaction():

                connection.execute(
                    """
                    UPDATE bronze.raw_documents
                    SET file_size = file_size + 1
                    WHERE id = %s
                      AND tenant_id = %s
                    """,
                    (
                        raw[0]["id"],
                        scope.tenant_id,
                    ),
                )

        # A referenced Bronze record must not be deleted.

        with pytest.raises(ForeignKeyViolation):
            with connection.transaction():

                connection.execute(
                    """
                    DELETE FROM bronze.raw_documents
                    WHERE id = %s
                      AND tenant_id = %s
                    """,
                    (
                        raw[0]["id"],
                        scope.tenant_id,
                    ),
                )

    assert scope.read_state() == original_state


def test_publication_advisory_lock(
    scope: PipelineScope,
) -> None:
    """Reject a second concurrent publication session."""
    with scope.manager.connect() as blocker:

        lock = blocker.execute(
            """
            SELECT pg_try_advisory_lock(
                %s::bigint
            ) AS acquired
            """,
            (PUBLICATION_LOCK_ID,),
        ).fetchone()

        assert lock is not None
        assert lock["acquired"] is True

        with pytest.raises(
            RuntimeError,
            match="Another publication process",
        ):
            scope.publish()

    # Closing the blocking connection releases the lock.

    assert scope.publish() == []