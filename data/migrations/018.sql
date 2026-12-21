-- Collection principale : reçoit `_external/` (motifs venus d'ailleurs). Par défaut la plus ancienne (plus petit id).
ALTER TABLE source_folder ADD COLUMN is_primary INTEGER NOT NULL DEFAULT 0;
UPDATE source_folder SET is_primary = 1
  WHERE id = (SELECT MIN(id) FROM source_folder WHERE synthetic = 0);
