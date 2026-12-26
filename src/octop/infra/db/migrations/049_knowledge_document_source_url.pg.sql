-- Schema v49: remember the web page a knowledge document was fetched from.

ALTER TABLE IF EXISTS knowledge_documents ADD COLUMN IF NOT EXISTS source_url TEXT NOT NULL DEFAULT '';
-- Per-base indexing and retrieval overrides.
ALTER TABLE IF EXISTS knowledge_bases ADD COLUMN IF NOT EXISTS config_json TEXT NOT NULL DEFAULT '{}';
UPDATE _schema_version SET version = 49;
