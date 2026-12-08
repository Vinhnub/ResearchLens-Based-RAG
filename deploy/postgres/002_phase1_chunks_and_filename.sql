-- Idempotent Phase 1 Step 1 upgrade for existing Phase 0 PostgreSQL databases
ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS filename VARCHAR(255) NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS document_chunks (
    chunk_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_id UUID NOT NULL,
    parent_text TEXT NOT NULL DEFAULT '',
    doc_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    kb_id UUID NOT NULL REFERENCES topic_knowledge_bases(id) ON DELETE CASCADE,
    doc_title VARCHAR(512) NOT NULL,
    page_number INT NOT NULL CHECK (page_number >= 1),
    section_title VARCHAR(255) NOT NULL DEFAULT 'Body',
    text TEXT NOT NULL,
    language VARCHAR(16) NOT NULL DEFAULT 'multi',
    publication_year INT,
    authors JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_reference_section BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE ingestion_jobs
    ADD COLUMN IF NOT EXISTS chunk_id UUID REFERENCES document_chunks(chunk_id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_id ON document_chunks (doc_id);
CREATE INDEX IF NOT EXISTS idx_document_chunks_kb_ref ON document_chunks (kb_id, is_reference_section);
CREATE INDEX IF NOT EXISTS idx_document_chunks_parent_id ON document_chunks (parent_id);
