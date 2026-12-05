-- Correction enregistrée d'un motif (échelle, rotation, retrait de points parasites), appliquée au fichier ENVOYÉ
-- uniquement (jamais à la source). width_mm/height_mm = dimensions attendues après correction.
CREATE TABLE pattern_fix (
  pattern_id INTEGER PRIMARY KEY REFERENCES pattern(id) ON DELETE CASCADE,
  scale REAL NOT NULL DEFAULT 1,
  quarter_turns INTEGER NOT NULL DEFAULT 0,
  trim INTEGER NOT NULL DEFAULT 0,
  width_mm REAL,
  height_mm REAL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
