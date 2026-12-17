"""Data models shared by the document processing pipeline."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RawDocument:
    """Represent an extracted document before transformation."""

    tenant_id: str
    source_name: str
    source_path: str
    raw_content: bytes
    file_format: str = "markdown"

    @property
    def content_hash(self) -> str:
        """Return the SHA-256 hash of the original file bytes."""
        return hashlib.sha256(self.raw_content).hexdigest()

    @property
    def file_size(self) -> int:
        """Return the original file size in bytes."""
        return len(self.raw_content)


@dataclass(frozen=True, slots=True)
class PreparedChunk:
    """Represent a searchable chunk prepared for Gold."""

    chunk_index: int
    section: str
    text: str
    embedding: tuple[float, ...]
    embedding_model: str


@dataclass(frozen=True, slots=True)
class PreparedDocument:
    """Represent a validated document prepared for publication."""

    tenant_id: str
    document_key: str
    title: str
    metadata: dict[str, object]
    chunks: tuple[PreparedChunk, ...]