-- Tags et familles multilingues : libellés FR/EN, index des termes (libellés, nom brut, alias).
-- Les libellés et les termes sont remplis par `core.tag_names.migrate_terms` (étape Python de `migrate`).
ALTER TABLE tag        ADD COLUMN label_fr TEXT;   -- NULL = pas de libellé dans cette langue
ALTER TABLE tag        ADD COLUMN label_en TEXT;
ALTER TABLE tag_family ADD COLUMN label_fr TEXT;
ALTER TABLE tag_family ADD COLUMN label_en TEXT;
-- Index de toutes les formes reconnues (libellé FR, EN, nom brut, alias). La clé primaire
-- rend un terme normalisé unique dans TOUTE la base : c'est elle qui interdit les doublons.
CREATE TABLE tag_term (term_key TEXT PRIMARY KEY,
  tag_id INTEGER NOT NULL REFERENCES tag(id) ON DELETE CASCADE, term TEXT NOT NULL);
CREATE INDEX idx_tag_term_tag ON tag_term(tag_id);
CREATE TABLE tag_family_term (term_key TEXT PRIMARY KEY,
  family_id INTEGER NOT NULL REFERENCES tag_family(id) ON DELETE CASCADE, term TEXT NOT NULL);
CREATE INDEX idx_tag_family_term_family ON tag_family_term(family_id);
