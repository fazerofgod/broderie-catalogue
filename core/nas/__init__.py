"""Collection partagée du NAS, en lecture seule (indexeur côté NAS, transport, synchro, cache). Sans Qt.

Une seule arborescence, servie en HTTP (LAN/Tailscale) ou lue sur un volume monté :
    <base>/embroidery_files/<rel_path>
    <base>/embroidery_files/settings/embroidery_index/{manifest.json, collection_index.sqlite, report_errors.json, thumbs/<sha256>.png}
"""
from __future__ import annotations

DEFAULT_URL = "https://valoomedia.tail3e30bd.ts.net"   # adresse publique par défaut ; réglage "" = désactivé
SITE = "nas_shared"                    # pattern_origin.site et Result.source
FILES_DIR = "embroidery_files"
SETTINGS_DIR = "settings"             # réglages et données du NAS, sous embroidery_files
INDEX_DIR = f"{FILES_DIR}/{SETTINGS_DIR}/embroidery_index"
MANIFEST = "manifest.json"
INDEX_DB = "collection_index.sqlite"
REPORT = "report_errors.json"
THUMBS = "thumbs"
SCHEMA_VERSION = 2

# Schéma de collection_index.sqlite (écrit par scripts/index_nas_collection.py, lu par core/explore_nas.py).
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS pattern(
    rel_path TEXT PRIMARY KEY, sha256 TEXT NOT NULL, size INTEGER, mtime_ns INTEGER,
    format TEXT, width_mm REAL, height_mm REAL, stitches INTEGER, colors INTEGER,
    palette TEXT, title TEXT, tags_text TEXT, thumb TEXT, exp_convertible INTEGER, exp_error TEXT);
CREATE INDEX IF NOT EXISTS pattern_sha ON pattern(sha256);
CREATE TABLE IF NOT EXISTS pattern_tag(rel_path TEXT NOT NULL, tag TEXT NOT NULL, PRIMARY KEY(rel_path, tag));
CREATE INDEX IF NOT EXISTS pattern_tag_tag ON pattern_tag(tag);
"""
# Table plein texte, séparée : un sqlite sans FTS5 garde le reste du schéma (repli LIKE sur tags_text).
FTS_SCHEMA = "CREATE VIRTUAL TABLE IF NOT EXISTS pattern_fts USING fts5(rel_path UNINDEXED, title, tags_text)"
