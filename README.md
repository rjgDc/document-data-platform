# Document Data Platform

[![CI](https://github.com/rjgDc/document-data-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/rjgDc/document-data-platform/actions/workflows/ci.yml)

**An incremental document ELT platform with PostgreSQL, pgvector, hybrid retrieval, and evidence-based answering.**

A portfolio project demonstrating end-to-end data engineering, from raw document ingestion and transactional data processing to searchable document representations and a REST API.

The platform uses synthetic insurance documents as a demonstration dataset. Its core architecture is designed to be reusable across document-oriented business domains.

## 1. Business Problem

Organizations frequently store business-critical information in documents that are difficult to search, maintain, and evaluate consistently.

This project addresses the following challenges:

- Preserving original documents and their provenance.
- Detecting document changes and avoiding duplicate ingestion.
- Managing historical and current document versions.
- Transforming unstructured documents into searchable information.
- Retrieving relevant evidence using lexical and vector-based search.
- Applying tenant, group, and metadata filters before retrieval.
- Returning traceable answers or abstaining when sufficient evidence is unavailable.

The platform supports human decision-making rather than replacing it.

## 2. Key Features

| Feature | Implementation |
|---|---|
| Incremental ELT | Raw document ingestion followed by database-backed transformation |
| Medallion Architecture | Bronze, Silver, and Gold PostgreSQL schemas |
| Idempotency | SHA-256 content hashing and database constraints |
| Document Versioning | Historical versions and current-version tracking |
| Data Integrity | Foreign keys, unique constraints, validation, and transactions |
| Failure Recovery | Processing states, rollback, and retry support |
| Data Lineage | Traceability from retrieved chunks to original documents |
| Full-Text Search | PostgreSQL tsvector, GIN index, and ts_rank |
| Vector Search | pgvector and cosine similarity |
| Hybrid Retrieval | Reciprocal Rank Fusion (RRF) |
| Evidence-Based Answering | Extractive answers with source references and optional detailed evidence |
| Controlled Abstention | Configurable lexical relevance checks |
| REST API | FastAPI and Pydantic |
| Infrastructure | Docker Compose, persistent volumes, and health checks |
| Quality Assurance | 101 automated tests and a dedicated evaluation pipeline |
| Continuous Integration | GitHub Actions workflow for build, ingestion, tests, and evaluation |

## 3. Architecture

```mermaid
flowchart TD
    A[Markdown Documents] --> B[Document Extraction]
    B --> C[Bronze: Raw Documents]
    C --> D[Validation and Transformation]
    D --> E[Silver: Versioned Documents]
    D --> F[Gold: Chunks and Embeddings]
    E --> F
    E --> G[Retrieval Filters]
    F --> G
    G --> H[Full-Text Search]
    G --> I[Vector Search]
    H --> J[Reciprocal Rank Fusion]
    I --> J
    J --> K[Answer Service]
    K --> L[FastAPI REST API]
    L --> M[Answer and Evidence]
```

### Bronze Layer

Preserves original document bytes and ingestion metadata.

Responsibilities:

- Raw document storage.
- SHA-256 content hashing.
- Duplicate detection.
- Source identification.
- Processing status tracking.

### Silver Layer

Contains validated and versioned documents.

Responsibilities:

- Metadata validation.
- Logical document identification.
- Historical version preservation.
- Current-version management.
- Referential integrity.

### Gold Layer

Contains retrieval-ready document representations.

Responsibilities:

- Document chunk storage.
- Deterministic vector embeddings.
- Full-text search representations.
- References to versioned source documents.

Silver and Gold publication is performed transactionally to prevent partially published documents.

## 4. Technology Stack

| Category | Technology |
|---|---|
| Programming Language | Python 3.12 |
| Relational Database | PostgreSQL 16 |
| Vector Extension | pgvector 0.8.1 |
| Database Access | Psycopg 3 |
| API Framework | FastAPI |
| Data Validation | Pydantic |
| Testing | pytest |
| Containerization | Docker and Docker Compose |
| CI | GitHub Actions |
| Source Format | Markdown with structured metadata |
| Embedding Baseline | Deterministic 64-dimensional hash embeddings |

No external AI service, API key, or paid model subscription is required.

## 5. Quick Start

### Prerequisites

- Docker with Docker Compose
- Git, if cloning the repository
- Available local ports 8000 and 5433

Python does not need to be installed on the host when running the application entirely through Docker.

### Step 1: Configure the environment

Run all commands from the repository root.

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Linux, macOS, or WSL:

```bash
cp .env.example .env
```

If an environment file already exists, preserve its configuration instead of overwriting it.

The environment file contains the local PostgreSQL configuration. Replace the example password with a suitable local development password before the first startup.

### Step 2: Build and start the application

```bash
docker compose up --build -d --wait
```

Docker Compose starts PostgreSQL and the FastAPI application.

On first startup, PostgreSQL automatically initializes the required extension, schemas, tables, and indexes.

### Step 3: Run the ELT pipeline

```bash
docker compose exec -T app python -m src.pipeline.elt
```

Expected output on a fresh database:

```text
Bronze inserted: 4
Bronze existing: 0
Documents completed: 4
Documents failed: 0
Gold chunks inserted: 5
```

Running the same command again demonstrates idempotency:

```text
Bronze inserted: 0
Bronze existing: 4
Documents completed: 0
Documents failed: 0
Gold chunks inserted: 0
```

### Step 4: Explore the API

- Swagger UI: http://localhost:8000/docs
- OpenAPI specification: http://localhost:8000/openapi.json
- Health endpoint: http://localhost:8000/health

### Alternative startup using Bash

```bash
bash run.sh
```

The startup script prepares the local environment if necessary, starts the services, and runs the incremental ELT pipeline.

### Stop the application

```bash
docker compose down
```

The PostgreSQL volume is preserved.

Do not use `docker compose down -v` unless you intentionally want to delete the database volume.

## 6. REST API

| Method | Endpoint | Description |
|---|---|---|
| GET | /health | Check database connectivity and application health |
| POST | /ingest | Run incremental ingestion of the bundled sample documents |
| POST | /ask | Retrieve relevant evidence and return an extractive answer |

### Example request

The demonstration dataset contains German-language insurance documents.

Use the `/ask` endpoint in Swagger UI with the following request body:

```json
{
  "query": "Ist grobe Fahrlässigkeit bei Glasbruch mitversichert?",
  "tenant_id": "demo",
  "user_groups": ["sachbearbeitung"],
  "produkt": "hausrat",
  "response_mode": "detailed",
  "limit": 5
}
```

The answer is extracted from the retrieved source document:

```text
Grobe Fahrlässigkeit ist bei Glasbruch bis 2.500 EUR mitversichert.
```

The response also includes source references and, in detailed mode, retrieval evidence and ranking information.

### Response modes

| Mode | Output |
|---|---|
| short | Extractive answer and compact source references |
| detailed | Extractive answer, source references, and detailed retrieval evidence |

If sufficient evidence cannot be identified, the application returns an abstained response rather than generating an unsupported answer.

## 7. Retrieval Strategy

The platform implements three retrieval approaches.

### Full-Text Search

PostgreSQL full-text search retrieves documents based on lexical matches.

The implementation uses a generated tsvector column, a GIN index, and ts_rank for relevance scoring.

### Vector Search

Document chunks and queries are represented using the same deterministic embedding provider.

Cosine similarity is calculated using pgvector.

The hash-based embedding provider is intentionally lightweight and does not require an external model. It represents lexical features rather than deep semantic meaning.

### Hybrid Retrieval

Reciprocal Rank Fusion combines the rankings produced by full-text and vector search.

The implementation merges results by chunk identifier and calculates the combined ranking score:

```text
RRF score = sum(1 / (k + rank))
```

The default RRF constant is 60.

Tenant, group, current-version, and optional product filters are applied before ranking and candidate limiting.

## 8. Testing and Evaluation

### Automated tests

```bash
docker compose exec -T app python -m pytest -q
```

Verified result:

```text
101 passed
```

The test suite covers:

- Database connectivity and schema initialization.
- Raw document ingestion and duplicate detection.
- Document validation and transformation.
- Incremental ELT and document versioning.
- Transaction rollback and failure recovery.
- Database constraints and publication locking.
- Retrieval filters and source provenance.
- Hybrid ranking.
- Answer relevance and abstention.
- API validation and database failure handling.

Tests involving persistent data use isolated test scopes and clean up their test records.

### Evaluation

```bash
docker compose exec -T app python -m tests.eval_run
```

Verified retrieval results on four answerable development cases:

| Retrieval Mode | Recall@3 | Hit Rate@3 | MRR@3 |
|---|---:|---:|---:|
| Full-Text Search | 1.00 | 1.00 | 1.00 |
| Vector Search | 0.75 | 0.75 | 0.75 |
| Hybrid Retrieval | 1.00 | 1.00 | 1.00 |

Verified answer evaluation results:

| Metric | Result |
|---|---:|
| Answerable Source Accuracy | 4/4 |
| Abstention Accuracy | 2/2 |
| End-to-End Source/Status Accuracy | 6/6 |

These results are based on a small synthetic development dataset and should not be interpreted as general-purpose retrieval or answer accuracy.

Hybrid retrieval did not outperform full-text search on this dataset.

The answer evaluation verifies source selection and answer status, not complete semantic or business correctness.

### Clean installation verification

The application was also tested in an isolated Docker Compose environment with a newly created PostgreSQL volume.

The verification included:

- Automatic database initialization.
- First-time document ingestion.
- Repeated ingestion without duplicate records.
- All 101 automated tests.
- All six source/status evaluation cases.

The clean database test reused cached Docker image layers.

## 9. Project Structure

```text
document-data-platform/
├── .github/
│   └── workflows/
│       └── ci.yml
├── data/
│   └── sample_docs/
├── docs/
├── eval/
│   └── questions.jsonl
├── sql/
│   └── 001_initial_schema.sql
├── src/
│   ├── answering/
│   ├── database/
│   ├── embeddings/
│   ├── pipeline/
│   ├── processing/
│   ├── retrieval/
│   ├── api.py
│   ├── api_models.py
│   ├── config.py
│   └── models.py
├── tests/
├── .env.example
├── .dockerignore
├── .gitignore
├── compose.yaml
├── Dockerfile
├── requirements.txt
├── run.sh
├── LICENSE
└── README.md
```

### Module responsibilities

| Module | Responsibility |
|---|---|
| pipeline | Document extraction, ingestion, and ELT orchestration |
| database | Connection management and SQL repositories |
| processing | Document validation, transformation, and chunking |
| embeddings | Deterministic embedding generation |
| retrieval | Hybrid retrieval orchestration and rank fusion |
| answering | Evidence selection and controlled abstention |
| api | REST endpoints and service orchestration |
| tests | Unit and database-backed integration tests |
| eval | Evaluation dataset |

## 10. Design Decisions

The project intentionally prioritizes understandable, testable, and reproducible data processing over infrastructure complexity.

Key decisions include:

- PostgreSQL as the central storage and retrieval engine.
- Explicit SQL and repository classes instead of an ORM.
- Raw document preservation before transformation.
- Transactional publication of validated documents and chunks.
- Database-enforced integrity constraints.
- Exact vector search rather than approximate nearest-neighbor indexing.
- Modular components with clearly separated responsibilities.
- A deterministic embedding and answering baseline without external AI dependencies.

## 11. Limitations

This project is a portfolio MVP, not a production-ready document intelligence system.

- Only Markdown document ingestion is currently supported.
- The demonstration dataset is small and synthetic.
- Hash embeddings do not provide deep semantic understanding.
- Answers are extractive rather than LLM-generated.
- Extracted passages may omit relevant conditions or surrounding context.
- Negation, temporal reasoning, and complex business rules are not reliably interpreted.
- Retrieval uses current technical document versions rather than business-effective historical validity.
- Tenant and group filters are based on client-provided request values and do not constitute authentication or secure authorization.
- The ingestion endpoint is not protected by an authentication mechanism.
- Vector retrieval uses exact search and has not been benchmarked at production scale.
- The complete dependency tree is not fully version-pinned.
- The evaluation dataset is a development dataset, not an independent benchmark.

The application is intended for local development and demonstration. Human review remains necessary for business decisions.

## 12. Potential Future Improvements

- Semantic embedding providers and optional LLM integration.
- Additional document formats.
- Authentication and server-side authorization.
- Business-effective document validity.
- Larger independent evaluation datasets.
- Content-level answer evaluation.
- Approximate nearest-neighbor vector indexes.
- Pipeline scheduling and monitoring.
- Database migrations and backup procedures.

These improvements are intentionally outside the current MVP scope.

## 13. Further Documentation

- [Architecture and Data Model](docs/architecture.md)
- [Testing and Evaluation](docs/evaluation.md)

## 14. License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.

The bundled documents contain synthetic demonstration data and are not intended for real-world insurance coverage decisions.
