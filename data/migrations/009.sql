-- Empreinte visuelle d'un motif (SigLIP, 768 valeurs float16 = 1536 octets) : permet de re-classer sans
-- ré-inférer si le vocabulaire change. `version` = espace d'embedding (core.vision.EMBED_VERSION) :
-- une version différente impose un nouveau calcul. Donnée dérivée, supprimée avec le motif.
CREATE TABLE pattern_vision (
  pattern_id INTEGER PRIMARY KEY REFERENCES pattern(id) ON DELETE CASCADE,
  version TEXT NOT NULL,
  embedding BLOB NOT NULL,
  computed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
