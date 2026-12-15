-- Motifs retirés du catalogue sans toucher aux fichiers : leurs chemins absolus sont ignorés par l'indexation.
CREATE TABLE excluded_path (
  path TEXT PRIMARY KEY,
  excluded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
