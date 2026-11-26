CREATE TABLE documents (
  id TEXT PRIMARY KEY,
  filename TEXT NOT NULL,
  sha256 TEXT UNIQUE NOT NULL,
  num_pages INTEGER,
  status TEXT NOT NULL,
  error TEXT,
  warnings_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);

CREATE TABLE chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  ord INTEGER NOT NULL,
  text TEXT NOT NULL,
  section_path TEXT NOT NULL,
  clause_ref TEXT,
  page_start INTEGER NOT NULL,
  page_end INTEGER NOT NULL,
  bboxes_json TEXT NOT NULL,
  parent_group INTEGER
);
CREATE INDEX idx_chunks_doc_ord ON chunks(doc_id, ord);

CREATE VIRTUAL TABLE chunks_fts USING fts5(
  text, section_path, content='chunks', content_rowid='id', tokenize='porter unicode61'
);

CREATE VIRTUAL TABLE chunk_vecs USING vec0(
  chunk_id INTEGER PRIMARY KEY,
  doc_id TEXT PARTITION KEY,
  embedding float[384] distance_metric=cosine
);
