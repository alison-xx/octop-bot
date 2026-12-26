import i18n from "../../i18n";
import { isOctopTheme } from "../../utils/desktopBridge";
import { request, requestBlob } from "../request";
import { botServerOnly } from "./botServerOnly";

export interface UpcomingJob {
  id: string;
  name: string;
  enabled: boolean;
  trigger: string;
  /** One line from the server, localized and in the server timezone. */
  schedule: string;
  next_run_at: number | null;
  can_toggle: boolean;
}

export interface LibraryFile {
  name: string;
  path: string;
  size: number | null;
  mime: string | null;
  created_at: number;
  thread_id: string;
  period: "today" | "week" | "older";
  url: string;
}

const bot = (id: string) => "/octop-bot/bots/" + encodeURIComponent(id);

interface OctopCronJob {
  id: string;
  name: string;
  enabled: boolean;
  trigger: string;
  task_type?: string;
}

const WEEKDAYS = new Set(["1-5", "mon-fri"]);
const WEEKENDS = new Set(["0,6", "6,0", "6-7", "sat,sun", "sun,sat"]);

/** A stock trigger as one line, like the Octop Bot server's ("Weekdays at 9:00"); raw when unusual. */
export function scheduleText(trigger: string): string {
  const cut = trigger.indexOf(":");
  const kind = trigger.slice(0, cut);
  const value = trigger.slice(cut + 1).trim();
  const t = (key: string, options: Record<string, unknown>) =>
    i18n.t("botTheme.schedule." + key, options);
  if (kind === "date")
    return t("once", { date: value.replace("T", " ").slice(0, 16) });
  if (kind === "interval") {
    const seconds = Number(value);
    if (seconds > 0 && seconds % 3600 === 0)
      return t("everyHours", { count: seconds / 3600 });
    if (seconds > 0 && seconds % 60 === 0)
      return t("everyMinutes", { count: seconds / 60 });
    return trigger;
  }
  if (kind !== "cron") return trigger;
  const [minute, hour, day, month, weekday] = value.split(/\s+/);
  if (
    !/^\d{1,2}$/.test(minute ?? "") ||
    !/^\d{1,2}$/.test(hour ?? "") ||
    day !== "*" ||
    month !== "*"
  )
    return value;
  const time = `${Number(hour)}:${minute.padStart(2, "0")}`;
  const days = weekday.toLowerCase();
  if (days === "*") return t("daily", { time });
  if (WEEKDAYS.has(days)) return t("weekdays", { time });
  if (WEEKENDS.has(days)) return t("weekends", { time });
  return value;
}

/** Theme build: a stock Octop lists the Bot's tasks through its own cron API. */
async function themeUpcoming(agentId: string, signal?: AbortSignal) {
  const rows = await request<OctopCronJob[]>(
    "/agents/" + encodeURIComponent(agentId) + "/cron",
    { signal },
  );
  const jobs: UpcomingJob[] = rows.map((job) => ({
    id: job.id,
    name: job.name,
    enabled: job.enabled,
    trigger: job.trigger,
    schedule: scheduleText(job.trigger),
    next_run_at: null,
    can_toggle:
      job.task_type !== "script" &&
      !(job.trigger.startsWith("date:") && !job.enabled),
  }));
  jobs.sort((a, b) => Number(b.enabled) - Number(a.enabled));
  return { timezone: "", jobs };
}

export const botProfileApi = {
  upcoming: (agentId: string, signal?: AbortSignal) =>
    isOctopTheme()
      ? themeUpcoming(agentId, signal)
      : request<{ timezone: string; jobs: UpcomingJob[] }>(
          bot(agentId) + "/upcoming",
          { signal },
        ),
  library: (agentId: string, signal?: AbortSignal) =>
    botServerOnly(() =>
      request<{ files: LibraryFile[] }>(bot(agentId) + "/library", { signal }),
    ),
  download: (agentId: string, path: string) =>
    requestBlob(
      "/agents/" +
        encodeURIComponent(agentId) +
        "/workspace/download?path=" +
        encodeURIComponent(path),
    ),
};
