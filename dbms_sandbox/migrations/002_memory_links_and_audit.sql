-- 002_memory_links_and_audit.sql
-- Adds memory relationship graph (supersedes/contradicts/supports) and audit trail

CREATE TABLE IF NOT EXISTS memory_links (
    id TEXT PRIMARY KEY,
    from_memory_id TEXT NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    to_memory_id TEXT NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    relation TEXT NOT NULL CHECK(relation IN ('supports', 'contradicts', 'supersedes')),
    created_at TEXT NOT NULL,
    UNIQUE (from_memory_id, to_memory_id, relation)
);

CREATE INDEX IF NOT EXISTS idx_memory_links_from ON memory_links (from_memory_id);
CREATE INDEX IF NOT EXISTS idx_memory_links_to ON memory_links (to_memory_id);

CREATE TABLE IF NOT EXISTS audit_log (
    id TEXT PRIMARY KEY,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target_id TEXT NOT NULL,
    before_summary TEXT,
    after_summary TEXT,
    source_ref TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_log_target ON audit_log (target_id, created_at);