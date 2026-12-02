CREATE TABLE analysis_cache (
  doc_key TEXT NOT NULL,
  kind TEXT NOT NULL,
  prompt_version TEXT NOT NULL,
  status TEXT NOT NULL,
  error TEXT,
  result_json TEXT,
  doc_ids_json TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  run_id TEXT,
  PRIMARY KEY (doc_key, kind)
);
