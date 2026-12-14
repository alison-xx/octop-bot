import { describe, expect, it, vi } from "vitest";

vi.mock("../../i18n", () => ({
  default: {
    t: (key: string, options: Record<string, unknown>) =>
      key.replace("botTheme.schedule.", "") + " " + JSON.stringify(options),
  },
}));

import { scheduleText } from "./botProfile";

describe("scheduleText", () => {
  it.each([
    ["cron:0 9 * * *", 'daily {"time":"9:00"}'],
    ["cron:30 8 * * 1-5", 'weekdays {"time":"8:30"}'],
    ["cron:0 10 * * 0,6", 'weekends {"time":"10:00"}'],
    ["interval:7200", 'everyHours {"count":2}'],
    ["interval:900", 'everyMinutes {"count":15}'],
    ["date:2026-10-18T09:00:00", 'once {"date":"2026-10-18 09:00"}'],
    // Anything unusual stays as written.
    ["cron:*/5 * * * *", "*/5 * * * *"],
    ["cron:0 9 1 * *", "0 9 1 * *"],
    ["agently:abc", "agently:abc"],
  ])("%s → %s", (trigger, text) => {
    expect(scheduleText(trigger)).toBe(text);
  });
});
