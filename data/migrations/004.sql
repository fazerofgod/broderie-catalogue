-- Regroupement des formats d'un même design : `lead_id` = motif principal de la carte (NULL = chef),
-- `preview_id` = variante qui fournit l'aperçu couleur (NULL = le chef). Données dérivées, recalculées
-- par `core.grouping.apply`.
ALTER TABLE pattern ADD COLUMN lead_id INTEGER REFERENCES pattern(id) ON DELETE SET NULL;
ALTER TABLE pattern ADD COLUMN preview_id INTEGER REFERENCES pattern(id) ON DELETE SET NULL;
ALTER TABLE pattern ADD COLUMN card_id INTEGER GENERATED ALWAYS AS (COALESCE(lead_id, id)) VIRTUAL;
CREATE INDEX idx_pattern_lead ON pattern(lead_id);
CREATE INDEX idx_pattern_preview ON pattern(preview_id);
CREATE INDEX idx_pattern_card ON pattern(card_id);
