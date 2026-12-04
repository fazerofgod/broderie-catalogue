ALTER TABLE pattern ADD COLUMN format TEXT NOT NULL DEFAULT 'exp';
ALTER TABLE pattern ADD COLUMN analyzed_version INTEGER NOT NULL DEFAULT 0;
ALTER TABLE pattern ADD COLUMN notes TEXT NOT NULL DEFAULT '';
ALTER TABLE pattern ADD COLUMN color_count INTEGER;
ALTER TABLE tag ADD COLUMN color TEXT;
ALTER TABLE tag ADD COLUMN name_key TEXT;
UPDATE tag SET name_key = fold(name);
CREATE INDEX idx_tag_key ON tag(name_key);
CREATE TABLE color_block_v2 (
  pattern_id INTEGER NOT NULL REFERENCES pattern(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL,
  origin TEXT NOT NULL CHECK (origin IN ('default','image','companion','manual','inf','edr','col','vp3','pes','pec','jef','hus','xxx','pcs','dst','emd','exp','sew','shv','vip')),
  rgb INTEGER NOT NULL CHECK (rgb BETWEEN 0 AND 16777215),
  thread_brand TEXT,
  thread_ref TEXT,
  layout_sig TEXT,
  stitch_count INTEGER,
  name TEXT,
  PRIMARY KEY (pattern_id, idx, origin)
);
INSERT INTO color_block_v2(pattern_id, idx, origin, rgb, thread_brand, thread_ref, layout_sig, stitch_count)
  SELECT pattern_id, idx, origin, rgb, thread_brand, thread_ref, layout_sig, stitch_count FROM color_block;
DROP TABLE color_block;
ALTER TABLE color_block_v2 RENAME TO color_block;
CREATE INDEX idx_pattern_format ON pattern(format);
CREATE INDEX idx_pattern_analyzed ON pattern(analyzed_version);
CREATE INDEX idx_pattern_favorite ON pattern(favorite);
CREATE INDEX idx_pattern_file_missing ON pattern_file(missing_since);
CREATE INDEX idx_companion_folder ON companion_file(folder_id, rel_path);
CREATE TABLE variant_file (
  id INTEGER PRIMARY KEY,
  folder_id INTEGER NOT NULL REFERENCES source_folder(id) ON DELETE CASCADE,
  rel_path TEXT NOT NULL,
  ext TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('embroidery','palette','image')),
  group_key TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime_ns INTEGER NOT NULL,
  UNIQUE(folder_id, rel_path)
);
CREATE INDEX idx_variant_group ON variant_file(folder_id, group_key);
CREATE TRIGGER tag_key_ai AFTER INSERT ON tag WHEN NEW.name_key IS NULL
BEGIN
  UPDATE tag SET name_key = fold(NEW.name) WHERE id = NEW.id;
END;
