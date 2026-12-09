-- Schema v45: company connectors (docs/octop-bot-enterprise.md §7.4, §13).
-- ``org_owned = 1`` marks a connector the company owns: members get it only through
-- ``org_assignments`` rules (no positive rule means nobody but its maintainer sees it), and
-- ``default`` / ``required`` rules attach it to their Bots. ``user_id`` stays the maintainer.

ALTER TABLE connectors ADD COLUMN IF NOT EXISTS org_owned INTEGER NOT NULL DEFAULT 0;

UPDATE _schema_version SET version = 45;
