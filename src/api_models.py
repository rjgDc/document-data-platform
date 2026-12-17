
"""Define request and response contracts for the document platform API."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


ResponseMode = Literal["short", "detailed"]

NonEmptyString = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
    ),
]


class AskRequest(BaseModel):
    """Validate a document-based question.

    Tenant and group identifiers are client-provided retrieval
    filters, not authenticated user identities.
    """

    model_config = ConfigDict(extra="forbid")

    query: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=4000,
        ),
    ]

    tenant_id: NonEmptyString = "demo"

    user_groups: list[NonEmptyString] = Field(
        default_factory=lambda: ["sachbearbeitung"]
    )

    produkt: NonEmptyString | None = None

    response_mode: ResponseMode = "detailed"

    limit: int = Field(default=5, ge=1, le=20)


class SourceReference(BaseModel):
    """Identify the document and chunk supporting an answer."""

    chunk_id: int
    document_key: str
    version: int
    source_path: str
    section: str


class Evidence(SourceReference):
    """Expose document content, lineage and retrieval metrics."""

    document_id: int
    raw_document_id: int

    doc_id: str | None = None
    produkt: str | None = None
    stand_datum: str | None = None

    source_name: str
    content_hash: str

    text: str
    embedding_model: str

    fts_score: float | None = None
    vector_score: float | None = None

    fts_rank: int | None = None
    vector_rank: int | None = None

    rrf_score: float


class AskResponse(BaseModel):
    """Return an extractive answer or an abstention result."""

    status: Literal["answered", "abstained"]
    answer: str
    response_mode: ResponseMode

    sources: list[SourceReference] = Field(
        default_factory=list
    )

    evidence: list[Evidence] = Field(
        default_factory=list
    )


class HealthResponse(BaseModel):
    """Describe application and database availability."""

    status: Literal["ok", "unavailable"]
    database: Literal["connected", "unavailable"]
    embedding_model: str


class IngestResponse(BaseModel):
    """Summarize an incremental ELT pipeline execution."""

    status: Literal["completed", "partial_failure"]

    bronze_inserted: int = Field(ge=0)
    bronze_existing: int = Field(ge=0)

    documents_completed: int = Field(ge=0)
    documents_failed: int = Field(ge=0)

    gold_chunks_inserted: int = Field(ge=0)

    embedding_model: str
