-- Schema v39: audit categories (docs/octop-bot-enterprise.md §7.8).
-- ``category`` groups actions for the enterprise audit page (auth, members, permissions,
-- resource, models, bots, knowledge, connectors, security, bot_action, system, other); new rows
-- get it from ``octop.infra.utils.audit_categories.category_for``, which this backfill mirrors.
-- ``department_id`` is the actor's main department when the row was written, so a member
-- who moves keeps their history where it happened. The actor is a username, or ``user:<id>``
-- as API-token events write it.

ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS category TEXT;
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS department_id TEXT;

UPDATE audit_log SET category = CASE
  WHEN action IN ('user.set_permissions', 'user.set_role') THEN 'permissions'
  WHEN substr(action, 1, 10) = 'user_role.' THEN 'permissions'
  WHEN substr(action, 1, 5) = 'auth.' THEN 'auth'
  WHEN substr(action, 1, 5) = 'user.' THEN 'members'
  WHEN substr(action, 1, 7) = 'invite.' THEN 'members'
  WHEN substr(action, 1, 10) = 'api_token.' THEN 'members'
  WHEN substr(action, 1, 6) = 'admin.' THEN 'members'
  WHEN substr(action, 1, 21) = 'enterprise.directory.' THEN 'members'
  WHEN substr(action, 1, 11) = 'enterprise.' THEN 'resource'
  WHEN substr(action, 1, 9) = 'provider.' THEN 'models'
  WHEN substr(action, 1, 6) = 'model.' THEN 'models'
  WHEN action = 'bot.tool' THEN 'bot_action'
  WHEN substr(action, 1, 6) = 'agent.' THEN 'bots'
  WHEN substr(action, 1, 5) = 'cron.' THEN 'bots'
  WHEN substr(action, 1, 7) = 'expert.' THEN 'bots'
  WHEN substr(action, 1, 14) = 'skill_package.' THEN 'bots'
  WHEN substr(action, 1, 10) = 'knowledge.' THEN 'knowledge'
  WHEN substr(action, 1, 10) = 'connector.' THEN 'connectors'
  WHEN substr(action, 1, 9) = 'security.' THEN 'security'
  WHEN substr(action, 1, 9) = 'webauthn.' THEN 'security'
  WHEN substr(action, 1, 8) = 'captcha.' THEN 'security'
  WHEN substr(action, 1, 4) = 'sso.' THEN 'security'
  WHEN substr(action, 1, 7) = 'backup.' THEN 'system'
  WHEN substr(action, 1, 6) = 'cloud.' THEN 'system'
  WHEN substr(action, 1, 4) = 'ops.' THEN 'system'
  WHEN substr(action, 1, 9) = 'computer.' THEN 'system'
  ELSE 'other'
END
WHERE category IS NULL;

UPDATE audit_log SET department_id = (
  SELECT u.department_id FROM users u
  WHERE u.username = audit_log.actor OR 'user:' || CAST(u.id AS TEXT) = audit_log.actor
  LIMIT 1
)
WHERE department_id IS NULL;

CREATE INDEX IF NOT EXISTS idx_audit_category ON audit_log(category, id);

UPDATE _schema_version SET version = 39;
