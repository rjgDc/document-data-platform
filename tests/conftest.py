"""Shared fixtures for PostgreSQL integration tests."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pytest

from src.config import DatabaseConfig
from src.database.connection import ConnectionManager


@dataclass(frozen=True)
class DatabaseTestScope:
    """Provide an isolated tenant and temporary document directory."""

    manager: ConnectionManager
    tenant_id: str
    docs_dir: Path


@pytest.fixture
def db_scope(tmp_path: Path) -> Iterator[DatabaseTestScope]:
    """Create an isolated test scope and clean up its database records."""

    manager = ConnectionManager(
        DatabaseConfig.from_env()
    )

    tenant_id = f"test-{uuid4().hex}"

    scope = DatabaseTestScope(
        manager=manager,
        tenant_id=tenant_id,
        docs_dir=tmp_path,
    )

    try:
        yield scope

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