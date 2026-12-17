# Architecture and Data Model

## 1. Architecture Overview

The Document Data Platform implements a modular, database-centered architecture for incremental document ingestion, transformation, retrieval, and evidence-based answering.

The system combines data engineering and information retrieval within a single deployable application.

### Architecture Goals

- Preserve original source documents.
- Support incremental and idempotent data processing.
- Maintain document history and provenance.
- Enforce data integrity at the database level.
- Separate ingestion, transformation, retrieval, and answering responsibilities.
- Provide reproducible local infrastructure.
- Support automated testing of individual components and complete workflows.
- Minimize external dependencies.

The architecture is intentionally designed as a modular monolith rather than a distributed microservice system.

## 2. System Context

```mermaid
flowchart LR
    A[Document Sources] --> B[ELT Pipeline]
    B --> C[(PostgreSQL and pgvector)]
    D[API Client] --> E[FastAPI]
    E --> F[Answer Service]
    F --> G[Retrieval Service]
    G --> C
    E --> B
    F --> E
    E --> D
```

The application consists of two main runtime services:

| Service | Responsibility |
|---|---|
| app | Python application, ELT pipeline, retrieval, answering, and REST API |
| db | PostgreSQL database with pgvector |

The ELT pipeline can be executed independently through the command line or triggered through the ingestion endpoint.

The application does not require ingestion during image construction or application startup.

## 3. ELT Architecture

### 3.1 Extract, Load, Transform

The platform follows an ELT-oriented approach:

1. Extract original document bytes and source information.
2. Load the original documents into the Bronze layer.
3. Read persisted raw documents for validation and transformation.
4. Publish validated document versions into the Silver layer.
5. Publish searchable chunks and embeddings into the Gold layer.

Transformation is orchestrated in Python after raw data has been persisted in PostgreSQL.

This is not a purely SQL-based ELT implementation. PostgreSQL provides persistent storage, integrity constraints, transactional publication, and retrieval capabilities, while Python performs document parsing and embedding generation.

```mermaid
flowchart TD
    A[Source Markdown Files] --> B[Extract Original Bytes]
    B --> C[Calculate SHA-256 Hash]
    C --> D{Already Ingested?}
    D -->|Yes| E[Reuse Existing Raw Record]
    D -->|No| F[Insert Bronze Record]
    E --> G[Select Pending Work]
    F --> G
    G --> H[Validate and Transform]
    H --> I{Valid Document?}
    I -->|No| J[Record Failure]
    I -->|Yes| K[Begin Publication Transaction]
    K --> L[Publish Silver Version]
    L --> M[Publish Gold Chunks]
    M --> N[Mark Bronze Completed]
    N --> O[Commit]
```

### 3.2 Why ELT Instead of ETL?

The original prototype transformed documents before storing their searchable representations.

The current architecture preserves the original documents before transformation.

This provides several advantages:

- Failed transformations do not destroy source information.
- Processing can be retried from persisted raw data.
- Original documents remain available for auditing.
- Transformation logic is separated from source extraction.
- Retrieved evidence can be traced back to the original document.

## 4. Medallion Architecture

The three data layers are implemented as PostgreSQL schemas rather than separate databases or storage systems.

| Layer | Schema | Purpose |
|---|---|---|
| Bronze | bronze | Original source data and ingestion metadata |
| Silver | silver | Validated and versioned documents |
| Gold | gold | Retrieval-ready document chunks and embeddings |

This design applies the logical principles of Medallion Architecture without introducing unnecessary distributed infrastructure.

### 4.1 Bronze Layer

Table: `bronze.raw_documents`

The Bronze layer stores original document content and ingestion information.

Important attributes:

| Attribute | Purpose |
|---|---|
| id | Primary identifier |
| tenant_id | Tenant association |
| source_name | Logical source identifier |
| source_path | Relative source document path |
| raw_content | Original document bytes |
| content_hash | SHA-256 content fingerprint |
| file_format | Source format |
| file_size | Original content size |
| ingested_at | Ingestion timestamp |
| processing_status | Processing lifecycle state |
| processed_at | Processing completion timestamp |
| error_message | Recorded processing failure |

Original document bytes are not overwritten by the normal ingestion workflow.

The current implementation does not enforce physical immutability through dedicated database privilege restrictions.

### 4.2 Silver Layer

Table: `silver.documents`

The Silver layer contains validated document versions and structured metadata.

Important attributes:

| Attribute | Purpose |
|---|---|
| id | Document version identifier |
| raw_document_id | Reference to the original Bronze record |
| tenant_id | Tenant association |
| document_key | Stable logical document identifier |
| version | Technical publication version |
| title | Document title |
| is_current | Current-version indicator |
| metadata | Validated JSONB metadata |
| validated_at | Validation timestamp |

Multiple historical versions can belong to the same logical document.

The database enforces that at most one version per tenant and logical document is marked as current.

### 4.3 Gold Layer

Table: `gold.chunks`

The Gold layer contains information optimized for retrieval.

Important attributes:

| Attribute | Purpose |
|---|---|
| id | Unique chunk identifier |
| document_id | Reference to a Silver document version |
| chunk_index | Position within the document |
| section | Section heading |
| text | Chunk content |
| embedding | 64-dimensional vector |
| embedding_model | Embedding provider identifier |
| search_vector | Generated PostgreSQL full-text representation |
| created_at | Creation timestamp |

The Gold layer does not duplicate all document metadata.

Metadata and provenance are retrieved through joins with the Silver and Bronze layers.

## 5. Relational Data Model

```mermaid
erDiagram
    RAW_DOCUMENTS ||--o| DOCUMENTS : "validated into"
    DOCUMENTS ||--o{ CHUNKS : "contains"

    RAW_DOCUMENTS {
        bigint id PK
        text tenant_id
        text source_name
        text source_path
        bytea raw_content
        char content_hash
        text file_format
        bigint file_size
        text processing_status
    }

    DOCUMENTS {
        bigint id PK
        bigint raw_document_id FK
        text tenant_id
        text document_key
        int version
        text title
        boolean is_current
        jsonb metadata
    }

    CHUNKS {
        bigint id PK
        bigint document_id FK
        int chunk_index
        text section
        text text
        vector embedding
        text embedding_model
        tsvector search_vector
    }
```

The diagram represents the main relationships and selected attributes. The complete physical schema is defined in `sql/001_initial_schema.sql`.

### 5.1 Cardinality

Bronze to Silver:

- One Bronze record can produce zero or one Silver document version.
- Failed or pending raw documents may not yet have a corresponding Silver record.

Silver to Gold:

- One Silver document version can be associated with multiple Gold chunks.
- Successfully published documents contain validated chunks.

### 5.2 Normalization

The relational model avoids unnecessary duplication of document-level metadata in the Gold layer.

Benefits include:

- Reduced redundancy.
- Consistent document metadata.
- Clear ownership of information.
- Improved referential integrity.
- Traceable document relationships.

The trade-off is that retrieval queries require joins across the data layers.

JSONB is used for flexible document metadata while stable identifiers and relationships remain relational.

This is a pragmatic combination of relational modeling and semi-structured metadata storage.

## 6. Incremental Processing and Idempotency

### 6.1 Change Detection

The platform calculates a SHA-256 hash from the original document bytes.

The ingestion identity consists of:

```text
tenant_id + source_name + source_path + content_hash
```

An unchanged document at the same source location is not inserted again.

A changed document produces a new Bronze record.

Identical content at different source locations can be stored separately because source provenance is part of the ingestion identity.

### 6.2 Idempotency

Repeated execution with unchanged source documents does not create additional Bronze records, Silver versions, or Gold chunks.

Verified demonstration results:

| Layer | Initial State | First Import | Repeated Import |
|---|---:|---:|---:|
| Bronze | 0 | 4 | 4 |
| Silver | 0 | 4 | 4 |
| Gold | 0 | 5 | 5 |

Idempotency is supported by application logic and database-enforced uniqueness constraints.

It is not dependent solely on checking existing records in Python.

### 6.3 Document Identity and Versioning

Source identity and logical document identity are separate concepts.

A logical document can have multiple source versions.

For example:

```text
hausrat_2024.md -> document_key: hausrat, version: 1
hausrat_2025.md -> document_key: hausrat, version: 2
```

After successful publication:

| Logical Document | Version | Current |
|---|---:|---|
| hausrat | 1 | false |
| hausrat | 2 | true |

Historical versions remain available in the database.

The version number represents technical publication history, not necessarily a document's business-effective date.

The current retrieval implementation selects current technical versions.

Historical business validity, such as selecting a contract version applicable on a particular date, is outside the current MVP.

### 6.4 Content Reappearance

The ingestion identity also determines how previously seen content is handled.

If a source changes from content A to B and subsequently returns to identical content A, the original Bronze identity is recognized.

The current implementation does not automatically create a new publication event for previously ingested identical content at the same source location.

This behavior is covered by the incremental pipeline tests and represents a deliberate content-based ingestion policy.

## 7. Data Integrity and Transaction Management

### 7.1 Database Constraints

The platform uses PostgreSQL constraints to enforce important data invariants.

| Constraint | Purpose |
|---|---|
| Primary keys | Unique record identification |
| Foreign keys | Referential integrity between layers |
| Composite foreign key | Consistent tenant association between Bronze and Silver |
| Unique constraints | Duplicate prevention |
| Partial unique index | At most one current document version |
| Check constraints | Valid record values and processing states |

Database constraints provide an additional protection layer if application logic fails.

### 7.2 Transactional Publication

Silver and Gold publication must succeed together.

A document version must not become visible as successfully published if its associated chunks cannot be stored.

```mermaid
flowchart TD
    A[Validated Document] --> B[Begin Transaction]
    B --> C[Update Current Version]
    C --> D[Insert Silver Document]
    D --> E[Insert Gold Chunks]
    E --> F[Mark Bronze Completed]
    F --> G{All Operations Successful?}
    G -->|Yes| H[Commit]
    G -->|No| I[Rollback]
    I --> J[Record Processing Failure]
```

If an operation fails:

- The publication transaction is rolled back.
- Partially inserted Silver and Gold records are not retained.
- Changes to the previous current-version state are rolled back.
- The original Bronze document remains available.
- Failure information is recorded separately.

### 7.3 Processing Lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> processing
    processing --> completed
    processing --> failed
    failed --> processing: Retry
    processing --> processing: Recovery
```

The processing lifecycle allows failed or interrupted work to be retried.

The original source file does not need to remain available for retrying an already persisted Bronze document.

### 7.4 Concurrent Publication

The publication workflow uses a PostgreSQL advisory lock to prevent multiple publication processes from running concurrently.

This reduces the risk of conflicting version updates and duplicate publication work.

The lock is intentionally coarse-grained.

It simplifies concurrency management but limits parallel publication throughput.

More granular locking and distributed processing are potential future improvements.

## 8. Document Transformation

The processing module is responsible for:

- Decoding source document bytes.
- Parsing structured Markdown metadata.
- Validating required document information.
- Checking tenant consistency.
- Identifying document sections.
- Creating document chunks.
- Generating embeddings.

The current implementation supports Markdown documents with structured metadata.

Chunk boundaries are based on document sections rather than a fixed token window.

This preserves meaningful document structure in the demonstration dataset.

Alternative chunking strategies may be necessary for longer or differently structured documents.

## 9. Embedding Architecture

The current embedding provider generates deterministic 64-dimensional hash vectors.

Model identifier:

```text
hash:64
```

The provider maps lexical token features into a fixed-dimensional vector representation.

Document embeddings are generated from the section heading and chunk text.

Query embeddings are generated from the query text.

Both use the same embedding provider.

### Advantages

- Deterministic output.
- No external model dependency.
- No API credentials.
- Low computational overhead.
- Reproducible tests.
- Simple debugging.

### Limitations

- No deep semantic representation.
- Potential hash collisions.
- Limited synonym recognition.
- No reliable contextual or linguistic reasoning.

The embedding model identifier is stored alongside each vector.

Vector retrieval filters stored embeddings by the expected model identifier.

A future embedding model migration would require a controlled re-embedding process and potentially a database schema change if the vector dimensionality changes.

## 10. Retrieval Architecture

The retrieval architecture separates SQL execution from ranking orchestration.

| Component | Responsibility |
|---|---|
| RetrievalRepository | Database queries, filtering, scoring, and provenance |
| RetrievalService | Candidate retrieval and rank fusion |
| AnswerService | Evidence selection and extractive answering |

### 10.1 Candidate Filtering

The retrieval queries apply the following filters before ranking and candidate limiting:

- Tenant identifier.
- Current technical document version.
- Allowed groups.
- Optional product metadata.
- Embedding model identifier for vector search.

Group metadata is validated conservatively.

Missing or malformed group metadata does not grant access.

An explicitly empty allowed-groups array represents a document accessible within the associated tenant.

These filters demonstrate document visibility logic.

They do not constitute secure authorization because the tenant and group values are supplied by the API client.

### 10.2 Full-Text Search

The platform uses native PostgreSQL full-text search.

Components:

- Generated `tsvector` column.
- PostgreSQL `simple` text search configuration.
- GIN index.
- `to_tsquery` query construction.
- `ts_rank` relevance scoring.

Query terms are extracted and combined using OR semantics.

SQL parameters are passed separately from the query structure.

This avoids constructing SQL statements directly from untrusted query values.

The implementation uses PostgreSQL relevance ranking, not BM25.

### 10.3 Vector Search

The platform uses pgvector cosine distance.

```text
Cosine similarity = 1 - cosine distance
```

The PostgreSQL `<=>` operator calculates cosine distance between the stored and query vectors.

The default minimum similarity threshold is 0.22.

Candidates below the configured threshold are excluded.

The current implementation uses exact vector search rather than approximate nearest-neighbor indexes.

This is appropriate for the small demonstration dataset but has not been evaluated at production scale.

### 10.4 Hybrid Retrieval

The two retrieval methods produce independently ranked candidate lists.

Reciprocal Rank Fusion combines these rankings.

```mermaid
flowchart TD
    A[User Query] --> B[Full-Text Search]
    A --> C[Query Embedding]
    C --> D[Vector Search]
    B --> E[Ranked FTS Candidates]
    D --> F[Ranked Vector Candidates]
    E --> G[Merge by Chunk ID]
    F --> G
    G --> H[Reciprocal Rank Fusion]
    H --> I[Final Ranked Results]
```

The fusion score is calculated as:

```text
RRF score = sum(1 / (k + rank))
```

Default configuration:

| Parameter | Default |
|---|---:|
| RRF constant | 60 |
| Candidate limit per retrieval method | 20 |
| Final result limit | 5 |
| Minimum vector similarity | 0.22 |

RRF combines rank positions rather than raw relevance scores.

This avoids directly comparing full-text scores and cosine similarity values, which have different meanings and distributions.

The RRF score is not a probability or a calibrated confidence value.

## 11. Answering Architecture

The AnswerService uses an extractive approach.

It does not generate new factual statements through a language model.

The answering workflow:

1. Retrieve ranked document chunks.
2. Tokenize the user query.
3. Remove configured stop words.
4. Calculate lexical query coverage.
5. Apply exact token and restricted prefix matching.
6. Reject chunks below the relevance threshold.
7. Select relevant source sentences.
8. Preserve their original order.
9. Return the extracted passage and source references.
10. Abstain if no candidate provides sufficient evidence.

The default minimum query coverage is 0.5.

The minimum token length for prefix matching is 5.

These values are heuristic development settings rather than independently calibrated thresholds.

### Response Modes

Short mode returns:

- Answer status.
- Extractive answer.
- Compact source references.

Detailed mode additionally returns retrieval evidence and ranking information.

### Abstention

Abstention is an explicit application outcome.

It indicates that the implemented relevance checks did not identify sufficient evidence.

It does not prove that the requested information is absent from the complete document collection.

### Limitations

The extractive answering method cannot reliably interpret negation, temporal relationships, or complex business rules.

Selected passages may omit surrounding conditions.

The system supports human review rather than autonomous business decisions.

## 12. Data Lineage and Provenance

Every retrieved chunk can be traced through the relational data model.

```mermaid
flowchart LR
    A[API Answer] --> B[Gold Chunk]
    B --> C[Silver Document Version]
    C --> D[Bronze Raw Document]
    D --> E[Original Document Bytes]
```

Available provenance includes:

- Chunk identifier.
- Document identifier.
- Logical document key.
- Document version.
- Source document identifier, where available.
- Section heading.
- Raw document identifier.
- Source name.
- Source path.
- Content hash.

Detailed retrieval evidence also includes the applicable full-text, vector, and fusion ranking information.

This supports explainability, debugging, and source verification.

Original bytes are retained in the Bronze layer, although the current REST API does not expose a dedicated original-document download endpoint.

## 13. Application Architecture

The Python application follows a layered and modular structure.

```mermaid
flowchart TD
    A[API Layer] --> B[Answer Service]
    A --> C[ELT Orchestration]
    B --> D[Retrieval Service]
    D --> E[Retrieval Repository]
    C --> F[Document Processing]
    C --> G[Persistence Repositories]
    F --> H[Embedding Provider]
    E --> H
    E --> I[Database Connection Manager]
    G --> I
    I --> J[(PostgreSQL)]
```

### Module Responsibilities

| Module | Responsibility |
|---|---|
| src/config.py | Environment-based configuration |
| src/models.py | Internal data structures |
| src/database/connection.py | Database connection management |
| src/database/bronze_repository.py | Raw document persistence |
| src/database/silver_repository.py | Document version persistence |
| src/database/gold_repository.py | Chunk persistence |
| src/database/retrieval_repository.py | Retrieval queries |
| src/pipeline/extract.py | Source extraction |
| src/pipeline/bronze.py | Bronze ingestion |
| src/pipeline/elt.py | ELT and publication orchestration |
| src/processing/markdown.py | Document validation and transformation |
| src/embeddings/hash_provider.py | Embedding generation |
| src/retrieval/service.py | Hybrid retrieval |
| src/answering/service.py | Evidence selection and answering |
| src/api_models.py | API request and response schemas |
| src/api.py | HTTP endpoints and service composition |

### Design Principles

**Single Responsibility Principle**

Individual modules focus on distinct processing or infrastructure responsibilities.

**Separation of Concerns**

Database queries, document transformation, retrieval ranking, answering, and HTTP handling are separated.

**Dependency Injection**

Service dependencies are supplied through constructors, allowing services to be tested with mocked repositories or retrieval components.

**Repository Pattern**

Database access is encapsulated in repository classes.

SQL remains explicit and independently inspectable.

**Composition**

The application combines specialized components rather than relying on a large inheritance hierarchy.

## 14. Infrastructure and Deployment

The local infrastructure is managed through Docker Compose.

```mermaid
flowchart TD
    A[Host API Client] -->|localhost:8000| B
    subgraph DockerNetwork[Docker Compose Network]
        B[FastAPI Container: 8000]
        C[PostgreSQL Container: 5432]
        B -->|db:5432| C
        C --> D[(Persistent Volume)]
    end
    E[Host Database Client] -->|localhost:5433| C
    F[SQL Initialization Script] --> C
```

### Infrastructure Characteristics

- Python 3.12 application container.
- PostgreSQL 16 with pgvector.
- Non-root application container user.
- Environment-based database configuration.
- Internal Docker networking.
- Configurable host port mappings.
- Persistent PostgreSQL named volume.
- Database and application health checks.
- Automatic initial schema creation.

The SQL initialization script runs when PostgreSQL initializes a new data directory.

Existing database volumes are not automatically migrated by modifying the initial schema script.

A versioned database migration mechanism is a potential future improvement.

### Environment Isolation

Separate Docker Compose project names can be used to create isolated environments.

The clean installation test used:

| Environment | API Host Port | Database Host Port |
|---|---:|---:|
| Development | 8000 | 5433 |
| Clean Test | 8001 | 5434 |

Each environment had its own containers, network, and database volume.

The internal container ports remained unchanged.

## 15. API and Operational Behavior

The application exposes three REST endpoints:

| Endpoint | Responsibility |
|---|---|
| GET /health | Database connectivity and health status |
| POST /ingest | Incremental ingestion of bundled sample documents |
| POST /ask | Retrieval and evidence-based answering |

Pydantic validates request and response structures.

Database connection failures are handled with HTTP 503 responses.

The application records operational information such as request status, processing counts, embedding model, and execution latency.

Normal request summary logs do not intentionally include complete query or document text.

The current implementation uses synchronous processing and database connections without a dedicated connection pool.

It is designed for local demonstration rather than high-concurrency production workloads.

## 16. Architecture Decisions and Trade-offs

| Decision | Rationale | Trade-off |
|---|---|---|
| PostgreSQL as central storage | Fewer infrastructure components and strong relational integrity | Shared database workload |
| Medallion schemas | Clear processing stages and traceability | Additional tables and joins |
| Original document preservation | Recovery, auditing, and provenance | Additional storage requirements |
| Explicit SQL | Transparency and database-level control | More manual query maintenance |
| JSONB metadata | Flexible document attributes | Some metadata constraints require additional validation |
| Transactional publication | Prevent inconsistent Silver and Gold states | Transaction management complexity |
| Global advisory lock | Simplified publication concurrency | Limited parallel throughput |
| Hash embeddings | Deterministic and dependency-free baseline | Limited semantic retrieval |
| Exact vector search | Simple and reproducible implementation | Limited scalability |
| Reciprocal Rank Fusion | Combines heterogeneous rankings | Scores are not calibrated confidence values |
| Extractive answering | Traceable source-based output | Limited reasoning and synthesis |
| Modular monolith | Simple deployment and clear component boundaries | Shared application runtime |

## 17. Security Boundaries

The current implementation demonstrates data visibility filtering, not production-grade security.

Important limitations:

- No authenticated user identity.
- No server-controlled tenant or group assignment.
- No protected ingestion endpoint.
- No database row-level security policy.
- No dedicated production database role architecture.
- No TLS termination or production API gateway.

Client-provided tenant and group values must not be trusted as authorization claims in a production environment.

The default Docker configuration binds published ports to localhost to support local development.

## 18. Scalability and Future Architecture

The architecture can be extended incrementally.

Potential improvements include:

- Additional source formats and source connectors.
- Scheduled or event-driven ingestion.
- Parallel document processing.
- Semantic embedding providers.
- Controlled embedding model migrations.
- Approximate nearest-neighbor indexes.
- Optional LLM-based answer generation.
- Server-side authorization.
- Business-effective document version selection.
- Connection pooling.
- Database migrations.
- Backup and restore procedures.
- Independent evaluation datasets.
- Operational monitoring.

These capabilities are not part of the current implementation.

## 19. Architecture Verification

The architecture has been verified through:

- Local Python tests.
- Docker-based automated tests.
- Database-backed integration tests.
- Transaction rollback and recovery tests.
- Document versioning and idempotency tests.
- Retrieval and API tests.
- A clean PostgreSQL initialization in an isolated Docker Compose environment.

The verified test suite contains 101 automated tests.

The six-case development evaluation achieved correct expected source and response status for all cases.

The clean database verification reused cached Docker image layers.

The GitHub Actions workflow is configured but its hosted execution has not yet been verified.

For detailed test coverage, evaluation methodology, and limitations, see [Testing and Evaluation](evaluation.md).