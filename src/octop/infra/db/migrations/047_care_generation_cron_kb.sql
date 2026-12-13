-- Schema v47: proactive care generation settings and cron knowledge bases.
-- Upstream folded these columns into its v28 (our 038), which already shipped
-- here, so they land as a new version. migrate.py applies this through
-- idempotent helpers. SQLite ALTER is not replay-safe.

ALTER TABLE cron_jobs ADD COLUMN knowledge_base_ids TEXT NOT NULL DEFAULT '[]';

-- Per-agent model, reasoning effort and deadline for proactive care generation.
ALTER TABLE proactive_care_config ADD COLUMN model_ref TEXT;
ALTER TABLE proactive_care_config ADD COLUMN reasoning_effort TEXT NOT NULL DEFAULT 'auto';
ALTER TABLE proactive_care_config ADD COLUMN generation_timeout_seconds INTEGER NOT NULL DEFAULT 30;
UPDATE _schema_version SET version = 47;
