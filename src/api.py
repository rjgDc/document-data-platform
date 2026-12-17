
"""Expose the document data platform through a REST API."""

from __future__ import annotations

import json
import logging
import time

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from src.answering.service import AnswerService
from src.api_models import (
    AskRequest,
    AskResponse,
    HealthResponse,
    IngestResponse,
)
from src.config import DatabaseConfig, PROJECT_ROOT
from src.database.connection import ConnectionManager
from src.database.retrieval_repository import RetrievalRepository
from src.embeddings.hash_provider import EMBEDDING_MODEL
from src.pipeline.elt import run_elt
from src.retrieval.service import RetrievalService


logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
)

logger = logging.getLogger("document-data-platform")


app = FastAPI(
    title="Document Data Platform",
    description=(
        "Incremental document ELT, hybrid retrieval "
        "and evidence-based extractive answering."
    ),
    version="0.1.0",
)


def get_connection_manager() -> ConnectionManager:
    """Create a connection manager using environment settings."""
    return ConnectionManager(
        DatabaseConfig.from_env()
    )


@app.get(
    "/health",
    response_model=HealthResponse,
    responses={
        503: {"model": HealthResponse},
    },
)
def health() -> HealthResponse | JSONResponse:
    """Check application and database availability."""
    try:
        manager = get_connection_manager()

        with manager.connect() as connection:
            connection.execute("SELECT 1").fetchone()

    except psycopg.Error:
        logger.exception("Database health check failed")

        response = HealthResponse(
            status="unavailable",
            database="unavailable",
            embedding_model=EMBEDDING_MODEL,
        )

        return JSONResponse(
            status_code=503,
            content=response.model_dump(),
        )

    return HealthResponse(
        status="ok",
        database="connected",
        embedding_model=EMBEDDING_MODEL,
    )


@app.post(
    "/ingest",
    response_model=IngestResponse,
)
def ingest() -> IngestResponse:
    """Run incremental ELT for the configured sample documents."""
    started = time.perf_counter()

    try:
        manager = get_connection_manager()

        bronze_results, publication_results = run_elt(
            manager,
            PROJECT_ROOT / "data" / "sample_docs",
            tenant_id="demo",
            source_name="sample_docs",
        )

    except psycopg.Error as exc:
        logger.exception("ELT database operation failed")

        raise HTTPException(
            status_code=503,
            detail="Database operation failed.",
        ) from exc

    except Exception as exc:
        logger.exception("ELT execution failed")

        raise HTTPException(
            status_code=500,
            detail="ELT execution failed.",
        ) from exc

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

    response = IngestResponse(
        status="partial_failure" if failed else "completed",
        bronze_inserted=inserted,
        bronze_existing=len(bronze_results) - inserted,
        documents_completed=completed,
        documents_failed=failed,
        gold_chunks_inserted=chunks,
        embedding_model=EMBEDDING_MODEL,
    )

    logger.info(
        json.dumps({
            "event": "ingest",
            **response.model_dump(),
            "latency_ms": round(
                (time.perf_counter() - started) * 1000,
                2,
            ),
        })
    )

    return response


@app.post(
    "/ask",
    response_model=AskResponse,
)
def ask(request: AskRequest) -> AskResponse:
    """Return an extractive answer with traceable sources."""
    started = time.perf_counter()

    try:
        manager = get_connection_manager()

        with manager.connect() as connection:
            repository = RetrievalRepository(connection)
            retrieval = RetrievalService(repository)
            answering = AnswerService(retrieval)

            result = answering.answer(
                query=request.query,
                tenant_id=request.tenant_id,
                user_groups=request.user_groups,
                produkt=request.produkt,
                response_mode=request.response_mode,
                limit=request.limit,
            )

        response = AskResponse.model_validate(result)

    except psycopg.Error as exc:
        logger.exception("Retrieval database operation failed")

        raise HTTPException(
            status_code=503,
            detail="Database operation failed.",
        ) from exc

    except Exception as exc:
        logger.exception("Answer processing failed")

        raise HTTPException(
            status_code=500,
            detail="Answer processing failed.",
        ) from exc

    logger.info(
        json.dumps({
            "event": "ask",
            "tenant_id": request.tenant_id,
            "response_mode": request.response_mode,
            "status": response.status,
            "sources": len(response.sources),
            "embedding_model": EMBEDDING_MODEL,
            "latency_ms": round(
                (time.perf_counter() - started) * 1000,
                2,
            ),
        })
    )

    return response
