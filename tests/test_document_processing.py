"""Unit tests for Markdown validation and transformation."""

import json

import pytest

from src.config import PROJECT_ROOT
from src.models import RawDocument
from src.pipeline.extract import extract_markdown_documents
from src.processing.markdown import transform_document


def test_demo_document_transformation() -> None:
    """Verify all demonstration documents and their chunks."""
    docs_dir = PROJECT_ROOT / "data" / "sample_docs"

    document_keys = json.loads(
        (docs_dir / "document_keys.json").read_text(
            encoding="utf-8"
        )
    )

    prepared = [
        transform_document(
            document,
            document_key_override=document_keys.get(
                document.source_path
            ),
        )
        for document in extract_markdown_documents(
            docs_dir,
            tenant_id="demo",
            source_name="sample_docs",
        )
    ]

    assert len(prepared) == 4

    chunks = [
        chunk
        for document in prepared
        for chunk in document.chunks
    ]

    assert len(chunks) == 5

    assert all(
        len(chunk.embedding) == 64
        for chunk in chunks
    )

    assert sum(
        document.document_key == "hausrat"
        for document in prepared
    ) == 2

    assert all(
        chunk.embedding_model == "hash:64"
        for chunk in chunks
    )


@pytest.mark.parametrize(
    "content",
    [
        b"Missing frontmatter.",
        b"---\ndoc_id: example\n---\nContent.",
        (
            b"---\ndoc_id: example\n"
            b"tenant_id: different_tenant\n"
            b"allowed_groups:\n---\nContent."
        ),
        (
            b"---\ndoc_id: example\n"
            b"tenant_id: demo\n"
            b"allowed_groups:\n---\n"
        ),
        b"\xff\xfe\xff",
    ],
)
def test_invalid_document(content: bytes) -> None:
    """Reject invalid metadata, content and encoding."""
    document = RawDocument(
        tenant_id="demo",
        source_name="test_source",
        source_path="invalid.md",
        raw_content=content,
    )

    with pytest.raises(ValueError):
        transform_document(document)


def test_domain_neutral_document() -> None:
    """Process a document outside the insurance domain."""
    document = RawDocument(
        tenant_id="demo",
        source_name="test_source",
        source_path="equipment.md",
        raw_content=(
            b"---\n"
            b"doc_id: equipment_001\n"
            b"document_key: equipment_manual\n"
            b"tenant_id: demo\n"
            b"allowed_groups: technicians\n"
            b"---\n"
            b"# Maintenance\n\n"
            b"Inspect equipment every month.\n"
        ),
    )

    result = transform_document(document)

    assert result.document_key == "equipment_manual"
    assert result.title == "Maintenance"
    assert result.metadata["allowed_groups"] == ["technicians"]
    assert len(result.chunks) == 1