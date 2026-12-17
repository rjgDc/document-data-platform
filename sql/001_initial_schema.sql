-- Initial database schema for the Document Data Platform.
-- Creates the Bronze, Silver and Gold layers.
-- This migration must be applied once to a new database.

BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA bronze;
CREATE SCHEMA silver;
CREATE SCHEMA gold;


-- =========================================================
-- BRONZE: Immutable source content and processing state
-- =========================================================

CREATE TABLE bronze.raw_documents (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    tenant_id TEXT NOT NULL
        CHECK (btrim(tenant_id) <> ''),

    source_name TEXT NOT NULL
        CHECK (btrim(source_name) <> ''),

    source_path TEXT NOT NULL
        CHECK (btrim(source_path) <> ''),

    raw_content BYTEA NOT NULL,

    content_hash CHAR(64) NOT NULL
        CHECK (content_hash ~ '^[0-9a-f]{64}$'),

    file_format TEXT NOT NULL,
    file_size BIGINT NOT NULL CHECK (file_size >= 0),

    ingested_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    processing_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (
            processing_status IN (
                'pending',
                'processing',
                'completed',
                'failed'
            )
        ),

    processed_at TIMESTAMPTZ,
    error_message TEXT,

    CONSTRAINT uq_raw_document_content
        UNIQUE (
            tenant_id,
            source_name,
            source_path,
            content_hash
        ),

    CONSTRAINT uq_raw_document_tenant
        UNIQUE (id, tenant_id),

    CONSTRAINT ck_raw_document_size
        CHECK (file_size = octet_length(raw_content)),

    CONSTRAINT ck_processing_result
        CHECK (
            (
                processing_status IN ('pending', 'processing')
                AND processed_at IS NULL
                AND error_message IS NULL
            )
            OR
            (
                processing_status = 'completed'
                AND processed_at IS NOT NULL
                AND error_message IS NULL
            )
            OR
            (
                processing_status = 'failed'
                AND processed_at IS NOT NULL
                AND error_message IS NOT NULL
                AND btrim(error_message) <> ''
            )
        )
);


-- =========================================================
-- SILVER: Validated and versioned documents
-- =========================================================

CREATE TABLE silver.documents (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    raw_document_id BIGINT NOT NULL UNIQUE,

    tenant_id TEXT NOT NULL
        CHECK (btrim(tenant_id) <> ''),

    document_key TEXT NOT NULL
        CHECK (btrim(document_key) <> ''),

    version INTEGER NOT NULL CHECK (version > 0),

    title TEXT NOT NULL
        CHECK (btrim(title) <> ''),

    is_current BOOLEAN NOT NULL DEFAULT TRUE,

    validated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    metadata JSONB NOT NULL
        CHECK (jsonb_typeof(metadata) = 'object'),

    CONSTRAINT fk_document_raw
        FOREIGN KEY (raw_document_id, tenant_id)
        REFERENCES bronze.raw_documents (id, tenant_id)
        ON DELETE RESTRICT,

    CONSTRAINT uq_document_version
        UNIQUE (tenant_id, document_key, version)
);


-- At most one current version per logical document.

CREATE UNIQUE INDEX uq_current_document
    ON silver.documents (tenant_id, document_key)
    WHERE is_current = TRUE;


-- =========================================================
-- GOLD: Searchable chunks and vector representations
-- =========================================================

CREATE TABLE gold.chunks (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    document_id BIGINT NOT NULL,

    chunk_index INTEGER NOT NULL
        CHECK (chunk_index >= 0),

    section TEXT,

    text TEXT NOT NULL
        CHECK (btrim(text) <> ''),

    embedding VECTOR(64) NOT NULL,

    embedding_model TEXT NOT NULL
        CHECK (btrim(embedding_model) <> ''),

    search_vector TSVECTOR
        GENERATED ALWAYS AS (
            to_tsvector('simple'::regconfig, text)
        ) STORED,

    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_chunk_document
        FOREIGN KEY (document_id)
        REFERENCES silver.documents (id)
        ON DELETE RESTRICT,

    CONSTRAINT uq_document_chunk
        UNIQUE (document_id, chunk_index)
);


-- Full-text search index.

CREATE INDEX idx_chunks_search_vector
    ON gold.chunks
    USING GIN (search_vector);

COMMIT;