-- Schema v45: departments a directory sync no longer finds are disabled, not deleted
-- (docs/octop-bot-enterprise.md §13.15, LDAP directory sync). ``disabled_at`` is set when the
-- department dropped out of the directory, for example after switching an LDAP sync between
-- groups and OUs; rules that name it keep matching nobody, and it comes back with its old id
-- when the directory lists it again.

ALTER TABLE org_departments ADD COLUMN IF NOT EXISTS disabled_at INTEGER;

UPDATE _schema_version SET version = 45;
