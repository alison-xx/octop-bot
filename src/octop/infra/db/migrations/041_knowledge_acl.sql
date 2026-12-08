-- Schema v41: company knowledge bases (docs/octop-bot-enterprise.md §7.3).
-- Who may read a base stays with the distribution rules (org_assignments, knowledge_base).
-- knowledge_base_acl names who may also edit it (upload, rename, folders) or manage it
-- (its settings and this list); a department row reaches its sub-departments.
-- knowledge_bases.member_file_access: download (default) or cite_only, where readers who
-- cannot edit only get search passages and their source, never the original file or full text.

CREATE TABLE IF NOT EXISTS knowledge_base_acl (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  kb_id        TEXT NOT NULL REFERENCES knowledge_bases(knowledge_base_id) ON DELETE CASCADE,
  subject_type TEXT NOT NULL,
  subject_id   TEXT NOT NULL DEFAULT '',
  permission   TEXT NOT NULL,
  created_by   INTEGER,
  created_at   INTEGER NOT NULL,
  UNIQUE (kb_id, subject_type, subject_id)
);
CREATE INDEX IF NOT EXISTS idx_knowledge_base_acl_subject
  ON knowledge_base_acl(subject_type, subject_id);

ALTER TABLE knowledge_bases ADD COLUMN member_file_access TEXT NOT NULL DEFAULT 'download';

UPDATE _schema_version SET version = 41;
