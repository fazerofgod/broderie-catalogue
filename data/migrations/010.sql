-- Nom de base en minuscules (sans dossier ni extension) de chaque fichier : sert à repérer un jumeau .exp du même
-- nom où qu'il soit dans la bibliothèque (règle « sans EXP », core.alerts). Séparateur de dossier : '/'.
ALTER TABLE pattern_file ADD COLUMN stem_key TEXT GENERATED ALWAYS AS (lower(
  CASE WHEN instr(substr(rel_path, length(rtrim(rel_path, replace(rel_path, '/', ''))) + 1), '.') > 0
       THEN substr(substr(rel_path, length(rtrim(rel_path, replace(rel_path, '/', ''))) + 1), 1,
            length(rtrim(substr(rel_path, length(rtrim(rel_path, replace(rel_path, '/', ''))) + 1),
            replace(substr(rel_path, length(rtrim(rel_path, replace(rel_path, '/', ''))) + 1), '.', ''))) - 1)
       ELSE substr(rel_path, length(rtrim(rel_path, replace(rel_path, '/', ''))) + 1) END)) VIRTUAL;
CREATE INDEX idx_pattern_file_stem ON pattern_file(stem_key);
