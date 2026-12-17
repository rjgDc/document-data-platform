"""Integration tests for the document data platform API."""

from unittest.mock import Mock

import psycopg
import pytest

from fastapi.testclient import TestClient

from src.api import app
from src.pipeline.elt import run_elt


@pytest.fixture
def client():
    """Provide a FastAPI test client."""

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def api_scope(db_scope):
    """Publish isolated documents for API integration tests."""

    def write_document(body: str) -> None:
        """Write a versioned test document."""

        content = (
            "---\n"
            "doc_id: equipment_001\n"
            "document_key: equipment_manual\n"
            f"tenant_id: {db_scope.tenant_id}\n"
            "allowed_groups: technicians\n"
            "produkt: equipment\n"
            "---\n"
            "# Maintenance\n\n"
            f"{body}\n"
        )

        path = db_scope.docs_dir / "equipment.md"
        path.write_text(content, encoding="utf-8")

    def publish() -> None:
        """Publish the document and verify successful processing."""

        _, results = run_elt(
            db_scope.manager,
            db_scope.docs_dir,
            tenant_id=db_scope.tenant_id,
            source_name="api_test",
        )

        assert results
        assert all(
            result.status == "completed"
            for result in results
        )

    write_document("Inspect equipment every month.")
    publish()

    write_document("Inspect equipment every week.")
    publish()

    return db_scope


def request_body(scope, **kwargs):
    """Build a valid API request for the isolated tenant."""

    body = {
        "query": "Inspect equipment",
        "tenant_id": scope.tenant_id,
        "user_groups": ["technicians"],
        "produkt": "equipment",
        "response_mode": "detailed",
        "limit": 5,
    }

    body.update(kwargs)

    return body


def test_health(client) -> None:
    """Verify API and PostgreSQL availability."""

    response = client.get("/health")

    assert response.status_code == 200

    assert response.json() == {
        "status": "ok",
        "database": "connected",
        "embedding_model": "hash:64",
    }


def test_detailed_answer(client, api_scope) -> None:
    """Return an answer with evidence from the current version."""

    response = client.post(
        "/ask",
        json=request_body(api_scope),
    )

    assert response.status_code == 200

    result = response.json()

    assert result["status"] == "answered"
    assert result["response_mode"] == "detailed"
    assert result["answer"] == "Inspect equipment every week."

    assert len(result["sources"]) == 1
    assert len(result["evidence"]) == 1

    source = result["sources"][0]
    evidence = result["evidence"][0]

    assert source["document_key"] == "equipment_manual"
    assert source["version"] == 2
    assert source["source_path"] == "equipment.md"

    assert evidence["chunk_id"] == source["chunk_id"]
    assert evidence["embedding_model"] == "hash:64"
    assert evidence["content_hash"]
    assert evidence["rrf_score"] > 0


def test_short_answer(client, api_scope) -> None:
    """Return a compact answer with a source reference."""

    response = client.post(
        "/ask",
        json=request_body(
            api_scope,
            response_mode="short",
        ),
    )

    assert response.status_code == 200

    result = response.json()

    assert result["status"] == "answered"
    assert result["response_mode"] == "short"
    assert result["answer"] == "Inspect equipment every week."
    assert len(result["sources"]) == 1
    assert result["evidence"] == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"user_groups": ["unauthorized"]},
        {"user_groups": []},
        {"produkt": "unknown"},
        {"query": "Quantum physics"},
    ],
)
def test_abstention(
    client,
    api_scope,
    overrides,
) -> None:
    """Abstain when no suitable permitted evidence is available."""

    response = client.post(
        "/ask",
        json=request_body(api_scope, **overrides),
    )

    assert response.status_code == 200

    result = response.json()

    assert result["status"] == "abstained"
    assert result["sources"] == []
    assert result["evidence"] == []


def test_tenant_isolation(client, api_scope) -> None:
    """Exclude documents belonging to another tenant."""

    response = client.post(
        "/ask",
        json=request_body(
            api_scope,
            tenant_id=f"{api_scope.tenant_id}-other",
        ),
    )

    assert response.status_code == 200

    result = response.json()

    assert result["status"] == "abstained"
    assert result["sources"] == []
    assert result["evidence"] == []


@pytest.mark.parametrize(
    "body",
    [
        {"query": ""},
        {"query": "   "},
        {"query": "equipment", "limit": 0},
        {"query": "equipment", "limit": 21},
        {"query": "equipment", "response_mode": "invalid"},
        {"query": "equipment", "unknown_field": True},
        {},
    ],
)
def test_invalid_request(client, body) -> None:
    """Reject invalid requests through Pydantic validation."""

    response = client.post(
        "/ask",
        json=body,
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "method, endpoint, body",
    [
        ("GET", "/health", None),
        ("POST", "/ask", {"query": "equipment"}),
        ("POST", "/ingest", None),
    ],
)
def test_database_unavailable(
    client,
    monkeypatch,
    method,
    endpoint,
    body,
) -> None:
    """Return HTTP 503 when PostgreSQL is unavailable."""

    manager = Mock()

    manager.connect.side_effect = psycopg.OperationalError(
        "Simulated internal database connection failure"
    )

    monkeypatch.setattr(
        "src.api.get_connection_manager",
        lambda: manager,
    )

    if method == "GET":
        response = client.get(endpoint)
    elif body is None:
        response = client.post(endpoint)
    else:
        response = client.post(endpoint, json=body)

    assert response.status_code == 503

    # Internal database errors must not reach the API client.
    assert "Simulated internal database" not in response.text

    if endpoint == "/health":
        assert response.json() == {
            "status": "unavailable",
            "database": "unavailable",
            "embedding_model": "hash:64",
        }



def test_ingest_idempotency(
    client,
    db_scope,
    monkeypatch,
) -> None:
    """Verify initial and repeated ingestion through the API."""

    scope = db_scope

    content = (
        "---\n"
        "doc_id: equipment_001\n"
        "document_key: equipment_manual\n"
        f"tenant_id: {scope.tenant_id}\n"
        "allowed_groups: technicians\n"
        "produkt: equipment\n"
        "---\n"
        "# Maintenance\n\n"
        "Inspect equipment every week.\n"
    )

    path = scope.docs_dir / "equipment.md"
    path.write_text(content, encoding="utf-8")

    def isolated_run_elt(
        manager,
        docs_dir,
        *,
        tenant_id,
        source_name,
    ):
        """Redirect API ingestion to isolated test documents."""

        return run_elt(
            scope.manager,
            scope.docs_dir,
            tenant_id=scope.tenant_id,
            source_name="api_ingest_test",
        )

    monkeypatch.setattr(
        "src.api.run_elt",
        isolated_run_elt,
    )

    # Initial ingestion.
    first_response = client.post("/ingest")

    assert first_response.status_code == 200

    assert first_response.json() == {
        "status": "completed",
        "bronze_inserted": 1,
        "bronze_existing": 0,
        "documents_completed": 1,
        "documents_failed": 0,
        "gold_chunks_inserted": 1,
        "embedding_model": "hash:64",
    }

    # Repeated ingestion of the same document.
    second_response = client.post("/ingest")

    assert second_response.status_code == 200

    assert second_response.json() == {
        "status": "completed",
        "bronze_inserted": 0,
        "bronze_existing": 1,
        "documents_completed": 0,
        "documents_failed": 0,
        "gold_chunks_inserted": 0,
        "embedding_model": "hash:64",
    }

    # Verify that the ingested document is searchable.
    ask_response = client.post(
        "/ask",
        json=request_body(scope),
    )

    assert ask_response.status_code == 200

    result = ask_response.json()

    assert result["status"] == "answered"
    assert result["answer"] == "Inspect equipment every week."
    assert result["sources"][0]["version"] == 1
