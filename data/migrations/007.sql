-- Familles de tailles : plusieurs cartes (chefs) qui sont des tailles d'un même dessin.
-- `family_id` = id de la carte représentante (NULL = pas de famille) ; `size_label` / `size_area`
-- décrivent la taille de la carte (mm² pour le tri). `unit_id` = unité d'affichage de la grille :
-- la famille si elle existe, sinon la carte. Données dérivées, recalculées par `core.grouping.apply`.
ALTER TABLE pattern ADD COLUMN family_id INTEGER REFERENCES pattern(id) ON DELETE SET NULL;
ALTER TABLE pattern ADD COLUMN size_label TEXT;
ALTER TABLE pattern ADD COLUMN size_area REAL;
ALTER TABLE pattern ADD COLUMN unit_id INTEGER GENERATED ALWAYS AS (COALESCE(family_id, card_id)) VIRTUAL;
CREATE INDEX idx_pattern_family ON pattern(family_id);
CREATE INDEX idx_pattern_unit ON pattern(unit_id);
