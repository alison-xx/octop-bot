import { request } from "../request";

/** A member who left the company and was not handed over yet. */
export interface PendingLeaver {
  user_id: number;
  username: string;
  display_name: string | null;
  department_id: string | null;
  /** Bots the recipient would get a copy of. */
  bots: number;
  knowledge_bases: number;
  cron_jobs: number;
}

export interface HandoverRecord {
  handover_id: string;
  from_user_id: number;
  from_username: string;
  /** Null when everything was archived. */
  to_user_id: number | null;
  created_by: string;
  created_at: number;
  /** Unix seconds; the leaver's archive, chats included, is deleted after this. */
  purge_after: number;
  purged_at: number | null;
  /** Set when the member came back before the archive was deleted. */
  cancelled_at: number | null;
  bots: { from: string; to: string; name: string }[];
  knowledge_bases: string[];
  cron_jobs: number;
  channels: number;
  connectors_deleted: number;
  connectors_moved: number;
}

export interface HandoverList {
  pending: PendingLeaver[];
  done: HandoverRecord[];
  archive_days: number;
}

export const enterpriseHandoverApi = {
  list: () => request<HandoverList>("/enterprise/handovers"),
  handOver: (fromUserId: number, toUserId: number | null) =>
    request<HandoverRecord>("/enterprise/handovers", {
      method: "POST",
      body: JSON.stringify({ from_user_id: fromUserId, to_user_id: toUserId }),
    }),
};
