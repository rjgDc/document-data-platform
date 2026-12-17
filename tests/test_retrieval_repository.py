"""PostgreSQL integration tests for document retrieval."""

from __future__ import annotations

import pytest

from src.database.retrieval_repository import RetrievalRepository
from src.pipeline.elt import run_elt


@pytest.fixture
def retrieval_scope(db_scope):
    """Publish isolated documents for retrieval integration tests."""

    def write_document(
        filename: str,
        document_key: str,
        body: str,
        groups: str = "technicians",
        product: str = "equipment",
    ) -> None:
        """Write a Markdown document with retrieval metadata."""

        content = (
            "---\n"
            f"doc_id: {document_key}\n"
            f"document_key: {document_key}\n"
            f"tenant_id: {db_scope.tenant_id}\n"
            f"allowed_groups: {groups}\n"
            f"produkt: {product}\n"
            "---\n"
            "# Maintenance\n\n"
            f"{body}\n"
        )

        path = db_scope.docs_dir / filename
        path.write_text(content, encoding="utf-8")

    def publish() -> None:
        """Execute ELT and verify successful publication."""

        _, results = run_elt(
            db_scope.manager,
            db_scope.docs_dir,
            tenant_id=db_scope.tenant_id,
            source_name="retrieval_test",
        )

        assert results
        assert all(
            result.status == "completed"
            for result in results
        )

    # Publish the initial document version.
    write_document(
        "equipment.md",
        "equipment_manual",
        "Inspect equipment every month.",
    )

    publish()

    # Publish a newer version and additional documents.
    write_document(
        "equipment.md",
        "equipment_manual",
        "Inspect equipment every week.",
    )

    write_document(
        "internal.md",
        "internal_manual",
        "Confidential maintenance instructions.",
        groups="supervisors",
    )

    write_document(
        "vehicle.md",
        "vehicle_manual",
        "Inspect vehicle tires regularly.",
        product="vehicle",
    )

    publish()

    return db_scope


def test_full_text_search(retrieval_scope) -> None:
    """Find a relevant document using PostgreSQL full-text search."""

    scope = retrieval_scope

    with scope.manager.connect() as connection:
        repository = RetrievalRepository(connection)

        hits = repository.search_fts(
            query="equipment",
            tenant_id=scope.tenant_id,
            user_groups=["technicians"],
        )

    assert len(hits) == 1
    assert hits[0]["document_key"] == "equipment_manual"
    assert hits[0]["fts_score"] > 0


def test_vector_search(retrieval_scope) -> None:
    """Verify relevant retrieval and identical embedding similarity."""

    scope = retrieval_scope

    with scope.manager.connect() as connection:
        repository = RetrievalRepository(connection)

        # Search using the document body.
        hits = repository.search_vector(
            query="Inspect equipment every week.",
            tenant_id=scope.tenant_id,
            user_groups=["technicians"],
            min_similarity=0.22,
        )

        # Search using the complete original embedding input.
        exact_hits = repository.search_vector(
            query="Maintenance Inspect equipment every week.",
            tenant_id=scope.tenant_id,
            user_groups=["technicians"],
            min_similarity=0.22,
        )

    # Verify relevant retrieval.
    assert hits
    assert hits[0]["document_key"] == "equipment_manual"
    assert hits[0]["version"] == 2
    assert 0.22 <= hits[0]["vector_score"] <= 1.0

    # Verify identical embedding similarity.
    assert exact_hits
    assert exact_hits[0]["document_key"] == "equipment_manual"
    assert exact_hits[0]["chunk_id"] == hits[0]["chunk_id"]

    assert exact_hits[0]["vector_score"] == pytest.approx(
        1.0,
        abs=1e-5,
    )


@pytest.mark.parametrize(
    "method",
    ["search_fts", "search_vector"],
)
def test_current_version_only(retrieval_scope, method) -> None:
    """Exclude historical document versions from retrieval."""

    scope = retrieval_scope

    with scope.manager.connect() as connection:
        repository = RetrievalRepository(connection)
        search = getattr(repository, method)

        hits = search(
            query="equipment",
            tenant_id=scope.tenant_id,
            user_groups=["technicians"],
            produkt="equipment",
        )

    assert hits
    assert all(hit["version"] == 2 for hit in hits)
    assert all("every week" in hit["text"] for hit in hits)


@pytest.mark.parametrize(
    "method",
    ["search_fts", "search_vector"],
)
def test_tenant_filter(retrieval_scope, method) -> None:
    """Prevent retrieval across tenant boundaries."""

    scope = retrieval_scope

    with scope.manager.connect() as connection:
        repository = RetrievalRepository(connection)
        search = getattr(repository, method)

        hits = search(
            query="equipment",
            tenant_id=f"{scope.tenant_id}-other",
            user_groups=["technicians"],
        )

    assert hits == []


@pytest.mark.parametrize(
    "method",
    ["search_fts", "search_vector"],
)
def test_group_filter(retrieval_scope, method) -> None:
    """Exclude documents unavailable to the requested groups."""

    scope = retrieval_scope

    with scope.manager.connect() as connection:
        repository = RetrievalRepository(connection)
        search = getattr(repository, method)

        denied = search(
            query="Confidential maintenance instructions.",
            tenant_id=scope.tenant_id,
            user_groups=["unauthorized"],
        )

        allowed = search(
            query="Confidential maintenance instructions.",
            tenant_id=scope.tenant_id,
            user_groups=["supervisors"],
        )

    assert denied == []
    assert allowed
    assert allowed[0]["document_key"] == "internal_manual"


@pytest.mark.parametrize(
    "method",
    ["search_fts", "search_vector"],
)
def test_product_filter(retrieval_scope, method) -> None:
    """Restrict retrieval to the requested product metadata."""

    scope = retrieval_scope

    with scope.manager.connect() as connection:
        repository = RetrievalRepository(connection)
        search = getattr(repository, method)

        hits = search(
            query="Inspect",
            tenant_id=scope.tenant_id,
            user_groups=["technicians"],
            produkt="vehicle",
        )

    assert hits
    assert all(hit["produkt"] == "vehicle" for hit in hits)
    assert all(
        hit["document_key"] == "vehicle_manual"
        for hit in hits
    )


@pytest.mark.parametrize(
    "method",
    ["search_fts", "search_vector"],
)
def test_empty_query(retrieval_scope, method) -> None:
    """Return no results for an empty search query."""

    scope = retrieval_scope

    with scope.manager.connect() as connection:
        repository = RetrievalRepository(connection)
        search = getattr(repository, method)

        hits = search(
            query="",
            tenant_id=scope.tenant_id,
            user_groups=["technicians"],
        )

    assert hits == []


def test_embedding_model_filter(retrieval_scope) -> None:
    """Exclude vectors created by an incompatible embedding model."""

    scope = retrieval_scope

    with scope.manager.connect() as connection:

        connection.execute(
            """
            UPDATE gold.chunks AS c
            SET embedding_model = %s
            FROM silver.documents AS d
            WHERE c.document_id = d.id
              AND d.tenant_id = %s
            """,
            ("incompatible:64", scope.tenant_id),
        )

        repository = RetrievalRepository(connection)

        hits = repository.search_vector(
            query="equipment",
            tenant_id=scope.tenant_id,
            user_groups=["technicians"],
        )

    assert hits == []


def test_document_provenance(retrieval_scope) -> None:
    """Verify that retrieval results reference their Bronze source."""

    scope = retrieval_scope

    with scope.manager.connect() as connection:
        repository = RetrievalRepository(connection)

        hits = repository.search_fts(
            query="equipment",
            tenant_id=scope.tenant_id,
            user_groups=["technicians"],
        )

        assert hits
        hit = hits[0]

        raw_document = connection.execute(
            """
            SELECT id, source_path, content_hash
            FROM bronze.raw_documents
            WHERE id = %s
              AND tenant_id = %s
            """,
            (hit["raw_document_id"], scope.tenant_id),
        ).fetchone()

    assert raw_document is not None
    assert hit["raw_document_id"] == raw_document["id"]
    assert hit["source_path"] == raw_document["source_path"]
    assert hit["content_hash"] == raw_document["content_hash"]
    assert hit["source_name"] == "retrieval_test"
    assert hit["source_path"] == "equipment.md"
    assert hit["version"] == 2


@pytest.mark.parametrize(
    "method",
    ["search_fts", "search_vector"],
)
def test_public_document_access(
    retrieval_scope,
    method,
) -> None:
    """Allow unrestricted group access within the same tenant."""

    scope = retrieval_scope

    with scope.manager.connect() as connection:

        connection.execute(
            """
            UPDATE silver.documents
            SET metadata = jsonb_set(
                metadata,
                '{allowed_groups}',
                '[]'::jsonb
            )
            WHERE tenant_id = %s
              AND document_key = %s
              AND is_current = TRUE
            """,
            (scope.tenant_id, "equipment_manual"),
        )

        repository = RetrievalRepository(connection)
        search = getattr(repository, method)

        # A request without group membership.
        allowed = search(
            query="Maintenance Inspect equipment every week.",
            tenant_id=scope.tenant_id,
            user_groups=[],
        )

        # A request from a different tenant.
        denied = search(
            query="Maintenance Inspect equipment every week.",
            tenant_id=f"{scope.tenant_id}-other",
            user_groups=[],
        )

    assert len(allowed) == 1
    assert allowed[0]["document_key"] == "equipment_manual"
    assert allowed[0]["version"] == 2

    assert denied == []


@pytest.mark.parametrize(
    "method",
    ["search_fts", "search_vector"],
)
@pytest.mark.parametrize(
    "invalid_groups",
    [
        None,
        "null",
        '"technicians"',
        '["technicians", 123]',
        '{"group": "technicians"}',
    ],
    ids=[
        "missing",
        "null",
        "string",
        "mixed_array",
        "object",
    ],
)
def test_invalid_group_metadata(
    retrieval_scope,
    method,
    invalid_groups,
) -> None:
    """Reject documents with invalid permission metadata."""

    scope = retrieval_scope

    with scope.manager.connect() as connection:

        if invalid_groups is None:
            connection.execute(
                """
                UPDATE silver.documents
                SET metadata = metadata - 'allowed_groups'
                WHERE tenant_id = %s
                  AND document_key = %s
                  AND is_current = TRUE
                """,
                (scope.tenant_id, "equipment_manual"),
            )

        else:
            connection.execute(
                """
                UPDATE silver.documents
                SET metadata = jsonb_set(
                    metadata,
                    '{allowed_groups}',
                    %s::jsonb
                )
                WHERE tenant_id = %s
                  AND document_key = %s
                  AND is_current = TRUE
                """,
                (
                    invalid_groups,
                    scope.tenant_id,
                    "equipment_manual",
                ),
            )

        repository = RetrievalRepository(connection)
        search = getattr(repository, method)

        hits = search(
            query="Maintenance Inspect equipment every week.",
            tenant_id=scope.tenant_id,
            user_groups=["technicians"],
            produkt="equipment",
        )

    assert hits == []
