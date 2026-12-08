PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS documents (
 id TEXT PRIMARY KEY, filename TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE,
 status TEXT NOT NULL, document_type TEXT NOT NULL DEFAULT '',
 batch_number TEXT NOT NULL DEFAULT '', inspector TEXT NOT NULL DEFAULT '',
 inspection_date TEXT NOT NULL DEFAULT '', defect_rate TEXT NOT NULL DEFAULT '',
 conclusion TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
 model TEXT NOT NULL DEFAULT '', ocr_json TEXT NOT NULL DEFAULT '[]',
 extraction_json TEXT NOT NULL DEFAULT '{}', warnings_json TEXT NOT NULL DEFAULT '[]',
 trace_json TEXT NOT NULL DEFAULT '[]', elapsed REAL NOT NULL DEFAULT 0,
 version INTEGER NOT NULL DEFAULT 0, assets_confirmed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_batch ON documents(batch_number);
CREATE INDEX IF NOT EXISTS idx_date ON documents(inspection_date);
CREATE TABLE IF NOT EXISTS pages (
 id INTEGER PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
 page_number INTEGER NOT NULL, path TEXT NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
 UNIQUE(document_id,page_number)
);
CREATE TABLE IF NOT EXISTS assets (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
 page_number INTEGER NOT NULL, kind TEXT NOT NULL, path TEXT NOT NULL,
 rect_json TEXT NOT NULL, method TEXT NOT NULL, sha256 TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
 id INTEGER PRIMARY KEY, document_id TEXT REFERENCES documents(id),
 action TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS queries (
 id TEXT PRIMARY KEY, question TEXT NOT NULL, plan_json TEXT NOT NULL,
 result_json TEXT NOT NULL, model TEXT NOT NULL, created_at TEXT NOT NULL
);
