-- État de lecture du .INF compagnon, porté par la ligne companion_file du .inf (kind='palette') :
-- `inf_status` ('ok'|'partial'|'invalid'; NULL = ligne qui n'est pas un .inf), `inf_format`
-- ('binary'|'text'), `inf_detail` (erreur, ou avertissements séparés par des sauts de ligne),
-- `inf_threads_json` (fils lus : [[ordre, rgb, nom, marque, référence], ...]).
-- Un motif sans .inf n'a aucune ligne (état « absent »). Données dérivées, réécrites à chaque analyse.
ALTER TABLE companion_file ADD COLUMN inf_status TEXT CHECK (inf_status IN ('ok','partial','invalid'));
ALTER TABLE companion_file ADD COLUMN inf_format TEXT;
ALTER TABLE companion_file ADD COLUMN inf_detail TEXT;
ALTER TABLE companion_file ADD COLUMN inf_threads_json TEXT;
CREATE INDEX idx_companion_inf ON companion_file(pattern_id) WHERE inf_status IS NOT NULL;
-- Les motifs déjà analysés avec un .inf sont réanalysés une fois pour renseigner l'état.
UPDATE pattern SET analyzed_version=0 WHERE id IN
  (SELECT pattern_id FROM companion_file WHERE kind='palette' AND lower(rel_path) LIKE '%.inf');
