-- Schema v43: offboarding handovers (docs/octop-bot-enterprise.md §5.4, §13.11).
-- One row per departure that was handed over (a member who comes back and leaves again
-- gets a new row; at most one row per member is open, i.e. neither purged nor cancelled). The recipient gets copies of the
-- member's Bots, plus their knowledge bases and scheduled tasks; the member's own account,
-- with its chats and Bot memory, stays disabled and is deleted at ``purge_after`` (90 days).
-- ``from_user_id`` has no foreign key: the purge deletes that account and keeps this record.
-- ``to_user_id`` is NULL when everything was archived. ``summary_json`` lists what moved.
-- ``purged_at`` is set when the purge ran; ``cancelled_at`` when the member came back first
-- (re-enabling the account cancels it at once).

CREATE TABLE IF NOT EXISTS org_handovers (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  handover_id   TEXT NOT NULL UNIQUE,
  from_user_id  INTEGER NOT NULL,
  from_username TEXT NOT NULL,
  to_user_id    INTEGER,
  summary_json  TEXT NOT NULL DEFAULT '{}',
  created_by    TEXT NOT NULL,
  created_at    INTEGER NOT NULL,
  purge_after   INTEGER NOT NULL,
  purged_at     INTEGER,
  cancelled_at  INTEGER
);

CREATE INDEX IF NOT EXISTS idx_org_handovers_due ON org_handovers(purge_after);
CREATE INDEX IF NOT EXISTS idx_org_handovers_from ON org_handovers(from_user_id);

UPDATE _schema_version SET version = 43;
