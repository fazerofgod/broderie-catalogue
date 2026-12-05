-- Bobines attribuées aux blocs de couleur d'un motif (« Définition des couleurs » à l'envoi) et
-- orientation choisie. Propres à la bibliothèque. `spool_id` référence la collection GLOBALE
-- (core.spools, fichier JSON hors base) : pas de clé étrangère, une bobine supprimée est ignorée à la
-- lecture. `block_index` = index du bloc dans le dessin (0 = première couleur, blocs vides inclus).
CREATE TABLE pattern_spool (
  pattern_id INTEGER NOT NULL REFERENCES pattern(id) ON DELETE CASCADE,
  block_index INTEGER NOT NULL CHECK (block_index >= 0),
  spool_id TEXT NOT NULL,
  PRIMARY KEY (pattern_id, block_index)
) WITHOUT ROWID;
-- Rotation par quarts de tour horaires (0..3) ; `source` : choix manuel ou suggestion automatique
-- (`score` = confiance 0..1 de la suggestion, NULL en manuel). L'EXP d'origine n'est jamais modifié :
-- la rotation s'applique au fichier ENVOYÉ.
CREATE TABLE pattern_orientation (
  pattern_id INTEGER PRIMARY KEY REFERENCES pattern(id) ON DELETE CASCADE,
  quarter_turns INTEGER NOT NULL CHECK (quarter_turns BETWEEN 0 AND 3),
  source TEXT NOT NULL CHECK (source IN ('manual','auto')),
  score REAL
);
