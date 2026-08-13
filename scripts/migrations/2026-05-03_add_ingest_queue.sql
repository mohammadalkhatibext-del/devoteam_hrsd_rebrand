-- Migration: add ingest_queue table for async chunker worker
-- Run after schema_oracle.sql

CREATE TABLE ingest_queue (
    job_id       VARCHAR2(36)    DEFAULT SYS_GUID() PRIMARY KEY,
    job_type     VARCHAR2(20)    NOT NULL,    -- 'rag' or 'agent'
    oci_path     VARCHAR2(1000)  NOT NULL,    -- OCI object key (not full URL)
    filename     VARCHAR2(500)   NOT NULL,
    mime_type    VARCHAR2(200)   NOT NULL,
    scope        VARCHAR2(20),               -- UI scope: 'public', 'private', 'minister', 'agent'
    db_scope     VARCHAR2(20),               -- DB scope: 'public', 'personal', 'minister', 'agent'
    agent_id     VARCHAR2(36),               -- populated for job_type='agent'
    uploaded_by  VARCHAR2(200)   NOT NULL,   -- user_id as string
    file_size    NUMBER,
    status       VARCHAR2(20)    DEFAULT 'pending',  -- pending | processing | done | failed
    error_msg    CLOB,
    created_at   TIMESTAMP       DEFAULT SYSTIMESTAMP,
    processed_at TIMESTAMP
);

CREATE INDEX idx_ingest_queue_status ON ingest_queue (status, created_at);
