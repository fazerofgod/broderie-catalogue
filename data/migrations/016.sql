-- Provenance d'un fichier de la collection (une ligne par empreinte, la première provenance connue est gardée) :
-- téléchargement de l'Explorer, dessin vectorisé automatiquement, import manuel, copie modifiée (parent_sha256 = parent
-- immédiat). Clé = sha256 du fichier (même empreinte que pattern.sha256) : survit aux réindexations et déplacements.
CREATE TABLE pattern_origin (
  sha256 TEXT PRIMARY KEY,
  parent_sha256 TEXT,
  site TEXT NOT NULL,
  item_key TEXT NOT NULL DEFAULT '',
  page_url TEXT NOT NULL DEFAULT '',
  download_url TEXT NOT NULL DEFAULT '',
  price TEXT NOT NULL DEFAULT '',
  license TEXT NOT NULL DEFAULT '',
  license_type TEXT NOT NULL DEFAULT 'unknown',
  author TEXT NOT NULL DEFAULT '',
  content_sha256 TEXT NOT NULL DEFAULT '',
  original_path TEXT NOT NULL DEFAULT '',
  width INTEGER,
  height INTEGER,
  status TEXT NOT NULL DEFAULT 'downloaded',
  fetched_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX idx_pattern_origin_content ON pattern_origin(content_sha256);
