CREATE TABLE source_folder (
  id INTEGER PRIMARY KEY,
  path TEXT NOT NULL UNIQUE,
  enabled INTEGER NOT NULL DEFAULT 1,
  last_scan TEXT
);
CREATE TABLE pattern (
  id INTEGER PRIMARY KEY,
  sha256 TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  stitch_count INTEGER,
  jump_count INTEGER,
  trim_count INTEGER,
  color_changes INTEGER,
  width_mm REAL,
  height_mm REAL,
  parse_error TEXT,
  parse_warning TEXT,
  favorite INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE pattern_file (
  id INTEGER PRIMARY KEY,
  pattern_id INTEGER NOT NULL REFERENCES pattern(id) ON DELETE CASCADE,
  folder_id INTEGER NOT NULL REFERENCES source_folder(id) ON DELETE CASCADE,
  rel_path TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime_ns INTEGER NOT NULL,
  missing_since TEXT,
  UNIQUE(folder_id, rel_path)
);
CREATE INDEX idx_pattern_file_pattern ON pattern_file(pattern_id);
CREATE TABLE tag (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL COLLATE NOCASE UNIQUE
);
CREATE TABLE pattern_tag (
  pattern_id INTEGER NOT NULL REFERENCES pattern(id) ON DELETE CASCADE,
  tag_id INTEGER NOT NULL REFERENCES tag(id) ON DELETE CASCADE,
  PRIMARY KEY (pattern_id, tag_id)
);
CREATE INDEX idx_pattern_tag_tag ON pattern_tag(tag_id);
CREATE TABLE color_block (
  pattern_id INTEGER NOT NULL REFERENCES pattern(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL,
  origin TEXT NOT NULL CHECK (origin IN ('default','image','companion','manual')),
  rgb INTEGER NOT NULL CHECK (rgb BETWEEN 0 AND 16777215),
  thread_brand TEXT,
  thread_ref TEXT,
  layout_sig TEXT,
  stitch_count INTEGER,
  PRIMARY KEY (pattern_id, idx, origin)
);
CREATE TABLE companion_file (
  id INTEGER PRIMARY KEY,
  pattern_id INTEGER NOT NULL REFERENCES pattern(id) ON DELETE CASCADE,
  folder_id INTEGER NOT NULL REFERENCES source_folder(id) ON DELETE CASCADE,
  rel_path TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('image','palette')),
  mtime_ns INTEGER NOT NULL,
  is_primary INTEGER NOT NULL DEFAULT 0,
  approximate INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_companion_pattern ON companion_file(pattern_id);
CREATE TABLE send_history (
  id INTEGER PRIMARY KEY,
  pattern_id INTEGER REFERENCES pattern(id) ON DELETE SET NULL,
  pattern_sha256 TEXT NOT NULL,
  remote_name TEXT NOT NULL,
  target TEXT NOT NULL,
  simulated INTEGER NOT NULL DEFAULT 0,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL CHECK (status IN ('running','ok','failed','cancelled','unknown')),
  error_code TEXT
);
CREATE INDEX idx_send_history_pattern ON send_history(pattern_id);
CREATE TABLE setting (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL
);
