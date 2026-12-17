"""End-to-end incremental ELT pipeline."""

from __future__ import annotations

import argparse
import json

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from src.config import DatabaseConfig, PROJECT_ROOT
from src.database.bronze_repository import (
    BronzeLoadResult,
    BronzeRepository,
)
from src.database.connection import ConnectionManager
from src.database.gold_repository import GoldRepository
from src.database.silver_repository import SilverRepository
from src.pipeline.bronze import load_bronze
from src.processing.markdown import transform_document


# Stable advisory lock identifier reserved for publication.
PUBLICATION_LOCK_ID = 0x444450


@dataclass(frozen=True, slots=True)
class PublicationResult:
    """Describe the processing outcome of a raw document."""

    raw_document_id: int
    source_path: str
    status: str
    version: int | None = None
    is_current: bool | None = None
    chunk_count: int = 0
    error: str | None = None


def load_document_keys(
    path: Path,
) -> dict[str, str]:
    """Read an optional source-specific document key mapping."""
    if not path.exists():
        return {}

    mapping = json.loads(
        path.read_text(encoding="utf-8")
    )

    if not isinstance(mapping, dict) or not all(
        isinstance(key, str)
        and key.strip()
        and isinstance(value, str)
        and value.strip()
        for key, value in mapping.items()
    ):
        raise ValueError(
            "Document key mapping must contain non-empty strings"
        )

    return mapping


def publish_pending(
    manager: ConnectionManager,
    *,
    tenant_id: str,
    source_name: str,
    document_keys: Mapping[str, str] | None = None,
) -> list[PublicationResult]:
    """Transform and publish pending or failed Bronze documents.

    Silver, Gold and the completed Bronze status are committed
    together. Failed publications are rolled back before the
    failure state is stored in a separate transaction.
    """
    results: list[PublicationResult] = []

    document_keys = document_keys or {}

    with manager.connect() as connection:

        lock = connection.execute(
            """
            SELECT pg_try_advisory_lock(
                %s::bigint
            ) AS acquired
            """,
            (PUBLICATION_LOCK_ID,),
        ).fetchone()

        if lock is None or not lock["acquired"]:
            raise RuntimeError(
                "Another publication process is already running"
            )

        # The session lock is released when the connection closes.

        bronze = BronzeRepository(connection)
        silver = SilverRepository(connection)
        gold = GoldRepository(connection)

        pending_ids = bronze.list_pending_ids(
            tenant_id=tenant_id,
            source_name=source_name,
        )

        for raw_document_id in pending_ids:

            raw_document = bronze.get_document(
                raw_document_id
            )

            with connection.transaction():
                bronze.set_status(
                    raw_document_id,
                    "processing",
                )

            try:
                prepared = transform_document(
                    raw_document,
                    document_key_override=document_keys.get(
                        raw_document.source_path
                    ),
                )

                with connection.transaction():

                    published = silver.insert_version(
                        raw_document_id,
                        prepared,
                    )

                    chunk_count = gold.insert_chunks(
                        published.document_id,
                        prepared.chunks,
                    )

                    bronze.set_status(
                        raw_document_id,
                        "completed",
                    )

            except Exception as exc:
                error = (
                    f"{type(exc).__name__}: {exc}"
                )[:1000]

                with connection.transaction():
                    bronze.set_status(
                        raw_document_id,
                        "failed",
                        error_message=error,
                    )

                results.append(
                    PublicationResult(
                        raw_document_id=raw_document_id,
                        source_path=raw_document.source_path,
                        status="failed",
                        error=error,
                    )
                )

            else:
                results.append(
                    PublicationResult(
                        raw_document_id=raw_document_id,
                        source_path=raw_document.source_path,
                        status="completed",
                        version=published.version,
                        is_current=published.is_current,
                        chunk_count=chunk_count,
                    )
                )

    return results


def run_elt(
    manager: ConnectionManager,
    docs_dir: Path,
    *,
    tenant_id: str,
    source_name: str,
) -> tuple[
    list[BronzeLoadResult],
    list[PublicationResult],
]:
    """Run incremental extraction, loading and publication."""
    document_keys = load_document_keys(
        docs_dir / "document_keys.json"
    )

    tenant_id = tenant_id.strip()
    source_name = source_name.strip()

    bronze_results = load_bronze(
        manager,
        docs_dir,
        tenant_id=tenant_id,
        source_name=source_name,
    )

    publication_results = publish_pending(
        manager,
        tenant_id=tenant_id,
        source_name=source_name,
        document_keys=document_keys,
    )

    return bronze_results, publication_results


def main() -> int:
    """Run the ELT pipeline from the command line."""
    parser = argparse.ArgumentParser(
        description="Run incremental document ELT."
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
    parser.add_argument(
        "--transform-only",
        action="store_true",
        help="Process stored Bronze documents without loading files",
    )

    args = parser.parse_args()

    manager = ConnectionManager(
        DatabaseConfig.from_env()
    )

    if args.transform_only:
        bronze_results = []

        publication_results = publish_pending(
            manager,
            tenant_id=args.tenant_id.strip(),
            source_name=args.source_name.strip(),
            document_keys=load_document_keys(
                args.docs_dir / "document_keys.json"
            ),
        )

    else:
        bronze_results, publication_results = run_elt(
            manager,
            args.docs_dir,
            tenant_id=args.tenant_id,
            source_name=args.source_name,
        )

    for result in publication_results:
        if result.status == "completed":
            print(
                f"COMPLETED: {result.source_path} "
                f"(version={result.version}, "
                f"current={result.is_current}, "
                f"chunks={result.chunk_count})"
            )

        else:
            print(
                f"FAILED: {result.source_path} "
                f"({result.error})"
            )

    inserted = sum(
        result.inserted
        for result in bronze_results
    )

    completed = sum(
        result.status == "completed"
        for result in publication_results
    )

    failed = sum(
        result.status == "failed"
        for result in publication_results
    )

    chunks = sum(
        result.chunk_count
        for result in publication_results
    )

    print(
        f"\nBronze inserted: {inserted}"
        f"\nBronze existing: {len(bronze_results) - inserted}"
        f"\nDocuments completed: {completed}"
        f"\nDocuments failed: {failed}"
        f"\nGold chunks inserted: {chunks}"
    )

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())