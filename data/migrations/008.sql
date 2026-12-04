-- Familles d'étiquettes (regroupement d'affichage et exclusivité) + étiquettes automatiques.
-- `tag_family.builtin` = famille d'origine (non supprimable par l'interface). `tag.family_id` : NULL = sans famille.
-- `pattern_tag.source` : 'manual' (posée à la main), 'auto_name' (déduite du nom), 'auto_vision' (reconnaissance visuelle).
-- `rejected` = 1 : étiquette automatique retirée par l'utilisateur, jamais réappliquée (ligne conservée).
CREATE TABLE tag_family (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL COLLATE NOCASE,
  name_key TEXT NOT NULL,
  color TEXT,
  sort INTEGER NOT NULL DEFAULT 0,
  builtin INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX idx_tag_family_key ON tag_family(name_key);
CREATE TRIGGER tag_family_key_au AFTER UPDATE OF name ON tag_family WHEN NEW.name_key IS NOT fold(NEW.name)
BEGIN
  UPDATE tag_family SET name_key = fold(NEW.name) WHERE id = NEW.id;
END;
INSERT INTO tag_family(name, name_key, color, sort, builtin) VALUES
  ('Animaux', fold('Animaux'), '#C9732B', 10, 1),
  ('Plantes et fleurs', fold('Plantes et fleurs'), '#4F8F3A', 20, 1),
  ('Personnages', fold('Personnages'), '#B04A7A', 30, 1),
  ('Pièces', fold('Pièces'), '#7A6A9E', 35, 1),
  ('Bâtiments', fold('Bâtiments'), '#8C6A4F', 40, 1),
  ('Vêtements et accessoires', fold('Vêtements et accessoires'), '#3F7F9E', 50, 1),
  ('Lettres et monogrammes', fold('Lettres et monogrammes'), '#5B5FC7', 60, 1),
  ('Fêtes', fold('Fêtes'), '#C0392B', 70, 1),
  ('Nourriture', fold('Nourriture'), '#D4A017', 80, 1),
  ('Véhicules', fold('Véhicules'), '#5D6D7E', 90, 1),
  ('Nature', fold('Nature'), '#2E9C8F', 100, 1),
  ('Géométrie et quilt', fold('Géométrie et quilt'), '#8E5BB5', 110, 1),
  ('Maison', fold('Maison'), '#A0815C', 120, 1);
ALTER TABLE tag ADD COLUMN family_id INTEGER REFERENCES tag_family(id) ON DELETE SET NULL;
CREATE INDEX idx_tag_family ON tag(family_id);
ALTER TABLE pattern_tag ADD COLUMN source TEXT NOT NULL DEFAULT 'manual'
  CHECK (source IN ('manual','auto_name','auto_vision'));
ALTER TABLE pattern_tag ADD COLUMN confidence REAL;
ALTER TABLE pattern_tag ADD COLUMN rejected INTEGER NOT NULL DEFAULT 0 CHECK (rejected IN (0,1));
CREATE INDEX idx_pattern_tag_auto ON pattern_tag(pattern_id) WHERE source <> 'manual';
CREATE INDEX idx_pattern_tag_rejected ON pattern_tag(tag_id) WHERE rejected = 1;
