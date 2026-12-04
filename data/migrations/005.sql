-- Image compagnon servant d'aperçu à une carte sans format couleur (NULL = tracé du chef ou `preview_id`).
ALTER TABLE pattern ADD COLUMN preview_img_folder INTEGER REFERENCES source_folder(id) ON DELETE SET NULL;
ALTER TABLE pattern ADD COLUMN preview_img_rel TEXT;
CREATE INDEX idx_pattern_preview_img ON pattern(preview_img_folder);
