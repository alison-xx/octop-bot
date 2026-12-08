-- Schema v38: the enterprise expert library (docs/octop-bot-enterprise.md §7.2).
-- ``published_experts.version`` counts republishes; ``locked_fields`` (JSON list of persona,
-- skills) are the parts a member cannot change on a Bot installed from it.
-- ``org_installs`` records which member got which distributed resource, and the Bot it became,
-- so installs stay idempotent: a "default" Bot the member removed is not installed again.

CREATE TABLE IF NOT EXISTS org_installs (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  resource_type TEXT NOT NULL,
  resource_key  TEXT NOT NULL,
  user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  agent_id      TEXT,
  version       INTEGER NOT NULL DEFAULT 0,
  removed       INTEGER NOT NULL DEFAULT 0,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL,
  UNIQUE (resource_type, resource_key, user_id)
);
CREATE INDEX IF NOT EXISTS idx_org_installs_agent ON org_installs(agent_id);

ALTER TABLE published_experts ADD COLUMN version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE published_experts ADD COLUMN locked_fields TEXT NOT NULL DEFAULT '[]';

UPDATE _schema_version SET version = 38;
