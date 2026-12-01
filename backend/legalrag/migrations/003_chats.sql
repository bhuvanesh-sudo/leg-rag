CREATE TABLE chats (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  doc_ids_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  rewritten_query TEXT,
  sources_json TEXT NOT NULL DEFAULT '[]',
  trace_json TEXT,
  verification_json TEXT,
  prompt_version TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX idx_messages_chat ON messages(chat_id, id);
