-- Journal de broderie, file de travail, collections/projets et fusion de doublons.
-- Les fusions sont par sha256 (clé stable) : elles survivent à un nouveau scan. Aucun fichier source n'est touché.
CREATE TABLE embroidery_log (
  id INTEGER PRIMARY KEY,
  pattern_id INTEGER REFERENCES pattern(id) ON DELETE SET NULL,
  sha256 TEXT,
  title TEXT,
  embroidered_at TEXT,
  fabric TEXT,
  hoop TEXT,
  photo_path TEXT,
  notes TEXT,
  metres_json TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX idx_embroidery_log_pattern ON embroidery_log(pattern_id);
CREATE INDEX idx_embroidery_log_date ON embroidery_log(embroidered_at, id);
CREATE TABLE work_queue (
  pattern_id INTEGER PRIMARY KEY REFERENCES pattern(id) ON DELETE CASCADE,
  position INTEGER NOT NULL,
  added_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX idx_work_queue_position ON work_queue(position);
CREATE TABLE collection (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL COLLATE NOCASE UNIQUE,
  kind TEXT NOT NULL DEFAULT 'collection' CHECK (kind IN ('collection','project')),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE collection_item (
  collection_id INTEGER NOT NULL REFERENCES collection(id) ON DELETE CASCADE,
  pattern_id INTEGER NOT NULL REFERENCES pattern(id) ON DELETE CASCADE,
  added_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  PRIMARY KEY (collection_id, pattern_id)
);
CREATE INDEX idx_collection_item_pattern ON collection_item(pattern_id);
CREATE TABLE pattern_merge (
  merged_sha TEXT PRIMARY KEY,
  kept_sha TEXT NOT NULL,
  merged_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX idx_pattern_merge_kept ON pattern_merge(kept_sha);
