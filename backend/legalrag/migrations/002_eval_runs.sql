CREATE TABLE eval_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  dataset TEXT NOT NULL,
  config_json TEXT NOT NULL,
  prompt_version TEXT,
  git_sha TEXT,
  metrics_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
