"""Bronze ingestion pipeline and command-line entry point."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.config import DatabaseConfig, PROJECT_ROOT
from src.database.bronze_repository import (
    BronzeLoadResult,
    BronzeRepository,
)
from src.database.connection import ConnectionManager
from src.pipeline.extract import extract_markdown_documents


def load_bronze(
    manager: ConnectionManager,
    docs_dir: Path,
    *,
    tenant_id: str,
    source_name: str,
) -> list[BronzeLoadResult]:
    """Extract and persist source documents incrementally.

    Each document is loaded in a separate transaction.
    Previously committed raw documents remain available
    if loading a later document fails.

    Args:
        manager: PostgreSQL connection manager.
        docs_dir: Directory containing source documents.
        tenant_id: Tenant assigned to the import.
        source_name: Stable identifier of the source.

    Returns:
        Load results for all processed source files.
    """
    results: list[BronzeLoadResult] = []

    with manager.connect() as connection:
        repository = BronzeRepository(connection)

        for document in extract_markdown_documents(
            docs_dir,
            tenant_id=tenant_id,
            source_name=source_name,
        ):
            with connection.transaction():
                result = repository.insert_or_get(document)

            results.append(result)

    return results


def main() -> None:
    """Run Bronze ingestion from the command line."""
    parser = argparse.ArgumentParser(
        description="Load raw Markdown documents into Bronze."
    )

    parser.add_argument(
        "--docs-dir",
        type=Path,
        default=PROJECT_ROOT / "data" / "sample_docs",
    )
    parser.add_argument(
        "--tenant-id",
        default="demo",
    )
    parser.add_argument(
        "--source-name",
        default="sample_docs",
    )

    args = parser.parse_args()

    config = DatabaseConfig.from_env()
    manager = ConnectionManager(config)

    results = load_bronze(
        manager,
        args.docs_dir,
        tenant_id=args.tenant_id,
        source_name=args.source_name,
    )

    for result in results:
        action = "INSERTED" if result.inserted else "EXISTING"

        print(
            f"{action}: {result.source_path} "
            f"(id={result.raw_document_id}, "
            f"status={result.processing_status})"
        )

    inserted = sum(result.inserted for result in results)

    print(
        f"\nFiles: {len(results)}"
        f"\nInserted: {inserted}"
        f"\nExisting: {len(results) - inserted}"
    )


if __name__ == "__main__":
    main()