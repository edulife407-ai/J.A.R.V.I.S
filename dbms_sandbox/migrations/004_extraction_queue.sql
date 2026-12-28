-- 004_extraction_queue.sql
-- Durable queue for idle-only background memory extraction (survives restarts & pauses)

CREATE TABLE IF NOT EXISTS extraction_queue (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'processing', 'done', 'skipped', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL,
    processed_at TEXT,
    UNIQUE (message_id)
);

CREATE INDEX IF NOT EXISTS idx_extraction_queue_status
    ON extraction_queue (status, created_at);