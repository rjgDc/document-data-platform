"""Integration tests for incremental Bronze ingestion."""

from pathlib import Path
from uuid import uuid4

from src.config import DatabaseConfig
from src.database.bronze_repository import BronzeRepository
from src.database.connection import ConnectionManager
from src.pipeline.extract import extract_markdown_documents


def test_incremental_bronze_import(tmp_path: Path) -> None:
    """Verify deduplication, change detection and raw byte storage."""
    manager = ConnectionManager(DatabaseConfig.from_env())

    tenant_id = f"test-{uuid4().hex}"
    source_path = tmp_path / "example.md"

    original = b"# Example\r\n\r\nOriginal content.\r\n"
    source_path.write_bytes(original)

    with manager.connect() as connection:
        with connection.transaction(force_rollback=True):
            repository = BronzeRepository(connection)

            document = next(
                extract_markdown_documents(
                    tmp_path,
                    tenant_id=tenant_id,
                    source_name="integration_test",
                )
            )

            first = repository.insert_or_get(document)
            second = repository.insert_or_get(document)

            assert first.inserted is True
            assert second.inserted is False

            assert (
                first.raw_document_id
                == second.raw_document_id
            )

            assert first.processing_status == "pending"

            source_path.write_bytes(
                b"# Example\r\n\r\nUpdated content.\r\n"
            )

            changed = next(
                extract_markdown_documents(
                    tmp_path,
                    tenant_id=tenant_id,
                    source_name="integration_test",
                )
            )

            third = repository.insert_or_get(changed)

            assert third.inserted is True
            assert (
                third.raw_document_id
                != first.raw_document_id
            )

            rows = connection.execute(
                """
                SELECT raw_content, content_hash
                FROM bronze.raw_documents
                WHERE tenant_id = %s
                ORDER BY id
                """,
                (tenant_id,),
            ).fetchall()

            assert len(rows) == 2

            assert rows[0]["raw_content"] == original
            assert rows[0]["content_hash"] == document.content_hash

            assert rows[1]["raw_content"] == changed.raw_content
            assert rows[1]["content_hash"] == changed.content_hash