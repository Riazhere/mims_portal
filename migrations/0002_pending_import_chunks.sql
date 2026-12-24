CREATE TABLE IF NOT EXISTS pending_import_chunks (
    token TEXT NOT NULL,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    payload TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (token, chunk_index)
) STRICT;

CREATE INDEX IF NOT EXISTS pending_import_chunks_created_at
    ON pending_import_chunks(created_at);
