-- Schema v43: the enterprise policy engine (docs/octop-bot-enterprise.md §7.6).
-- One row sets one policy key for one scope: the whole company (org, scope_id ''), a
-- department (and its sub-departments), a user group, a role template or one user.
-- value_json holds the JSON value; locked stops lower scopes from overriding it.
-- The company data switches that lived in settings move here as org-scope rows.

CREATE TABLE IF NOT EXISTS org_policies (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  scope_type  TEXT NOT NULL,
  scope_id    TEXT NOT NULL DEFAULT '',
  policy_key  TEXT NOT NULL,
  value_json  TEXT NOT NULL,
  locked      INTEGER NOT NULL DEFAULT 0,
  updated_by  INTEGER,
  updated_at  INTEGER NOT NULL,
  UNIQUE (scope_type, scope_id, policy_key)
);
CREATE INDEX IF NOT EXISTS idx_org_policies_key ON org_policies(policy_key);

INSERT INTO org_policies (scope_type, scope_id, policy_key, value_json, locked, updated_at)
SELECT 'org', '', 'data.watermark', CASE WHEN value = '1' THEN 'true' ELSE 'false' END, 0,
       CAST(strftime('%s', 'now') AS INTEGER)
FROM settings WHERE key = 'enterprise.watermark'
ON CONFLICT (scope_type, scope_id, policy_key) DO NOTHING;

INSERT INTO org_policies (scope_type, scope_id, policy_key, value_json, locked, updated_at)
SELECT 'org', '', 'data.action_recording', CASE WHEN value = '1' THEN 'true' ELSE 'false' END, 0,
       CAST(strftime('%s', 'now') AS INTEGER)
FROM settings WHERE key = 'enterprise.action_recording'
ON CONFLICT (scope_type, scope_id, policy_key) DO NOTHING;

UPDATE _schema_version SET version = 43;
