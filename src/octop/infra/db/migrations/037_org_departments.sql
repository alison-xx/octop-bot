-- Schema v37: enterprise departments (docs/octop-bot-enterprise.md §5.3).
-- Departments come from the company's directory (Lynxce on a Lynxce-hosted instance) and are
-- read-only here. ``path`` lists the department ids from the root down, "/a/b/c/", so a
-- department assignment that includes children matches without a recursive query.
-- ``users.department_id`` is the member's main department; ``employment_status`` is
-- active, suspended or left (a member who left the company keeps their rows for handover).

CREATE TABLE IF NOT EXISTS org_departments (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  department_id TEXT NOT NULL UNIQUE,
  parent_id     TEXT,
  name          TEXT NOT NULL,
  path          TEXT NOT NULL,
  external_id   TEXT UNIQUE,
  sort_order    INTEGER NOT NULL DEFAULT 0,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL
);

ALTER TABLE users ADD COLUMN department_id TEXT;
ALTER TABLE users ADD COLUMN employment_status TEXT NOT NULL DEFAULT 'active';

UPDATE _schema_version SET version = 37;
