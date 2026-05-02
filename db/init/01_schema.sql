-- Enable pgvector
CREATE EXTENSION IF NOT EXISTS vector;

-- ── Reference / lookup tables ────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS facilities (
    facility_id   INTEGER PRIMARY KEY,
    facility_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS categories (
    category_id       SERIAL  PRIMARY KEY,
    name              TEXT    NOT NULL UNIQUE,
    limble_category_id INTEGER UNIQUE
);

CREATE TABLE IF NOT EXISTS statuses (
    status_id       SERIAL  PRIMARY KEY,
    name            TEXT    NOT NULL UNIQUE,
    limble_status_id INTEGER UNIQUE
);

CREATE TABLE IF NOT EXISTS priorities (
    priority_id       SERIAL  PRIMARY KEY,
    name              TEXT    NOT NULL UNIQUE,
    limble_priority_id INTEGER UNIQUE
);

-- ── Core domain tables ───────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS assets (
    asset_id    INTEGER PRIMARY KEY,
    facility_id INTEGER NOT NULL REFERENCES facilities(facility_id),
    asset_name  TEXT,
    asset_type  TEXT
);

CREATE INDEX IF NOT EXISTS idx_assets_facility_type
    ON assets (facility_id, asset_type);

CREATE TABLE IF NOT EXISTS work_orders (
    work_order_id        INTEGER PRIMARY KEY,   -- Limble taskID
    facility_id          INTEGER NOT NULL REFERENCES facilities(facility_id),
    asset_id             INTEGER REFERENCES assets(asset_id),
    category_id          INTEGER REFERENCES categories(category_id),
    status_id            INTEGER REFERENCES statuses(status_id),
    priority_id          INTEGER REFERENCES priorities(priority_id),
    task_name            TEXT,
    task_type            INTEGER,               -- NULL for non-integer / Unknown
    created_at           TIMESTAMPTZ,
    completed_at         TIMESTAMPTZ,
    description          TEXT,                  -- HTML-stripped
    completion_notes     TEXT,                  -- HTML-stripped completionNotes
    requestor_name       TEXT,
    requestor_description TEXT                  -- HTML-stripped
);

CREATE INDEX IF NOT EXISTS idx_work_orders_facility
    ON work_orders (facility_id);

CREATE INDEX IF NOT EXISTS idx_work_orders_asset
    ON work_orders (asset_id);

CREATE INDEX IF NOT EXISTS idx_work_orders_status
    ON work_orders (status_id);

CREATE INDEX IF NOT EXISTS idx_work_orders_created_at
    ON work_orders (created_at);

-- ── Notes (from /v2/tasks/{id}/instructions) ─────────────────────────────────

CREATE TABLE IF NOT EXISTS work_order_notes (
    note_id       SERIAL PRIMARY KEY,
    work_order_id INTEGER NOT NULL REFERENCES work_orders(work_order_id) ON DELETE CASCADE,
    note_text     TEXT NOT NULL,
    created_at    TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_work_order_notes_work_order
    ON work_order_notes (work_order_id);

-- ── Vector / chunk store ─────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS document_chunks (
    chunk_id       SERIAL PRIMARY KEY,
    work_order_id  INTEGER NOT NULL REFERENCES work_orders(work_order_id) ON DELETE CASCADE,
    chunk_index    INTEGER NOT NULL,
    chunk_text     TEXT NOT NULL,
    embedding      vector(1536),
    source_type    TEXT NOT NULL CHECK (source_type IN ('description', 'note', 'combined')),
    source_note_id INTEGER REFERENCES work_order_notes(note_id) ON DELETE SET NULL,
    created_at     TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (work_order_id, chunk_index)
);

-- IVFFlat index — requires at least ~1000 rows before it outperforms exact scan.
-- Created here; Postgres will use it once the table is large enough.
CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding
    ON document_chunks USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

-- ── Ingestion bookkeeping ────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS ingestion_log (
    work_order_id    INTEGER PRIMARY KEY REFERENCES work_orders(work_order_id) ON DELETE CASCADE,
    last_ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    webhook_event_type TEXT
);
