-- 003_fts5_search.sql
-- Zero-RAM SQLite FTS5 keyword indexes (derived & rebuildable from authoritative tables)

CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    subject,
    content,
    normalized_key,
    content='memories',
    content_rowid='rowid',
    tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, subject, content, normalized_key)
    VALUES (new.rowid, new.subject, new.content, new.normalized_key);
END;

CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, subject, content, normalized_key)
    VALUES ('delete', old.rowid, old.subject, old.content, old.normalized_key);
END;

CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, subject, content, normalized_key)
    VALUES ('delete', old.rowid, old.subject, old.content, old.normalized_key);
    INSERT INTO memories_fts(rowid, subject, content, normalized_key)
    VALUES (new.rowid, new.subject, new.content, new.normalized_key);
END;

CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    content,
    content='messages',
    content_rowid='rowid',
    tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, content)
    VALUES (new.rowid, new.content);
END;

CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, content)
    VALUES ('delete', old.rowid, old.content);
END;

CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, content)
    VALUES ('delete', old.rowid, old.content);
    INSERT INTO messages_fts(rowid, content)
    VALUES (new.rowid, new.content);
END;

-- Backfill any pre-existing rows into the FTS5 indexes
INSERT INTO memories_fts(memories_fts) VALUES('rebuild');
INSERT INTO messages_fts(messages_fts) VALUES('rebuild');