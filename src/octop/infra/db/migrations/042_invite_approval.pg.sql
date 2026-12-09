-- Schema v42: enterprise invite links that need an administrator's approval
-- (docs/octop-bot-enterprise.md §5.4, §13). An account redeemed from such a link is created
-- disabled with ``employment_status = 'pending'`` until an administrator approves it;
-- ``department_id`` puts the new member in a department.

ALTER TABLE user_invites ADD COLUMN IF NOT EXISTS require_approval INTEGER NOT NULL DEFAULT 0;
ALTER TABLE user_invites ADD COLUMN IF NOT EXISTS department_id TEXT;

UPDATE _schema_version SET version = 42;
