-- ResearchLens-Based-RAG PostgreSQL 16 Initial Schema
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- 1. Users & RBAC
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255) NOT NULL UNIQUE,
    full_name VARCHAR(255) NOT NULL,
    password_hash TEXT NOT NULL,
    role VARCHAR(32) NOT NULL DEFAULT 'researcher',
    preferred_language VARCHAR(16) NOT NULL DEFAULT 'en',
    storage_quota_mb INT NOT NULL DEFAULT 2048,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Topic Knowledge Bases (1 Topic KB <-> 1 Qdrant Collection + 1 MinIO Prefix)
CREATE TABLE IF NOT EXISTS topic_knowledge_bases (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug VARCHAR(128) NOT NULL UNIQUE,
    name VARCHAR(255) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    topic_domain VARCHAR(128) NOT NULL DEFAULT 'general',
    language_mode VARCHAR(16) NOT NULL DEFAULT 'multi',
    visibility VARCHAR(32) NOT NULL DEFAULT 'private',
    owner_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    vector_collection VARCHAR(160) NOT NULL UNIQUE,
    raw_prefix VARCHAR(255) NOT NULL,
    embedding_model VARCHAR(128) NOT NULL DEFAULT 'BAAI/bge-m3',
    chunk_size INT NOT NULL DEFAULT 400,
    chunk_overlap INT NOT NULL DEFAULT 60,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Per-Topic RBAC Memberships
CREATE TABLE IF NOT EXISTS kb_memberships (
    kb_id UUID NOT NULL REFERENCES topic_knowledge_bases(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    permission VARCHAR(32) NOT NULL DEFAULT 'viewer',
    granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (kb_id, user_id)
);

-- 4. Academic Documents Metadata
CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kb_id UUID NOT NULL REFERENCES topic_knowledge_bases(id) ON DELETE CASCADE,
    title VARCHAR(512) NOT NULL,
    authors JSONB NOT NULL DEFAULT '[]'::jsonb,
    publication_year INT,
    doi TEXT,
    language VARCHAR(16) NOT NULL DEFAULT 'multi',
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    raw_object_key TEXT NOT NULL,
    parsed_object_key TEXT,
    file_hash VARCHAR(64),
    file_size_bytes BIGINT NOT NULL DEFAULT 0,
    page_count INT NOT NULL DEFAULT 0,
    chunk_count INT NOT NULL DEFAULT 0,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    error_message TEXT,
    uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. Async Ingestion & Vector Sync Jobs
CREATE TABLE IF NOT EXISTS ingestion_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_type VARCHAR(32) NOT NULL,
    kb_id UUID NOT NULL REFERENCES topic_knowledge_bases(id) ON DELETE CASCADE,
    doc_id UUID REFERENCES documents(id) ON DELETE CASCADE,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    attempts INT NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

-- 6. Researcher Query Audit Logs
CREATE TABLE IF NOT EXISTS query_audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    kb_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    query_text TEXT NOT NULL,
    query_mode VARCHAR(32) NOT NULL,
    response_language VARCHAR(16) NOT NULL,
    latency_ms INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Performance Indexes
CREATE INDEX IF NOT EXISTS idx_documents_kb_status ON documents (kb_id, status);
CREATE INDEX IF NOT EXISTS idx_documents_pub_year ON documents (publication_year);
CREATE INDEX IF NOT EXISTS idx_ingestion_jobs_status_created ON ingestion_jobs (status, created_at);
