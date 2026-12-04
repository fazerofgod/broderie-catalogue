-- Étiquettes : fusion des doublons de clé (casse/accents), unicité, trigger de mise à jour ;
-- dossiers source « synthétiques » (fiches de démonstration sans fichier, jamais scannées).
INSERT OR IGNORE INTO pattern_tag(pattern_id, tag_id)
  SELECT pt.pattern_id, k.keep FROM pattern_tag pt
  JOIN tag t ON t.id = pt.tag_id
  JOIN (SELECT name_key, MIN(id) AS keep FROM tag GROUP BY name_key) k ON k.name_key = t.name_key
  WHERE t.id <> k.keep;
DELETE FROM tag WHERE id NOT IN (SELECT MIN(id) FROM tag GROUP BY name_key);
CREATE UNIQUE INDEX idx_tag_key_unique ON tag(name_key);
CREATE TRIGGER tag_key_au AFTER UPDATE OF name ON tag WHEN NEW.name_key IS NOT fold(NEW.name)
BEGIN
  UPDATE tag SET name_key = fold(NEW.name) WHERE id = NEW.id;
END;
ALTER TABLE source_folder ADD COLUMN synthetic INTEGER NOT NULL DEFAULT 0;
