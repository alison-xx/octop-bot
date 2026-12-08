-- Schema v36: enterprise resource assignments (docs/octop-bot-enterprise.md §6.2).
-- One row says how one subject (the whole company, a department, a user group, a role
-- template or one user) gets one resource: available, default, required or denied.
-- The user-group visibility layer now reads these rows; every resource_group_grant row is
-- copied as a group subject with mode "available". resource_group_grant stays one more
-- version and is no longer written.

CREATE TABLE IF NOT EXISTS org_assignments (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  resource_type    TEXT NOT NULL,
  resource_key     TEXT NOT NULL,
  subject_type     TEXT NOT NULL,
  subject_id       TEXT NOT NULL DEFAULT '',
  mode             TEXT NOT NULL DEFAULT 'available',
  include_children INTEGER NOT NULL DEFAULT 1,
  created_by       INTEGER,
  created_at       INTEGER NOT NULL,
  UNIQUE (resource_type, resource_key, subject_type, subject_id)
);
CREATE INDEX IF NOT EXISTS idx_org_assignments_subject
  ON org_assignments(subject_type, subject_id);

INSERT OR IGNORE INTO org_assignments
  (resource_type, resource_key, subject_type, subject_id, mode, include_children, created_at)
SELECT resource_type, resource_key, 'group', user_group_id, 'available', 1,
       CAST(strftime('%s', 'now') AS INTEGER)
FROM resource_group_grant;

UPDATE _schema_version SET version = 36;
