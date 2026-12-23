import { Input, Segmented, Select, Spin } from "antd";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import TabBar from "../../../components/TabLabel/TabBar";
import {
  botEnterpriseCloudApi,
  type CloudDirectory,
  type CloudOverview,
  type EnterpriseQuotaReport,
} from "../../../api/modules/botEnterprise";
import { useServerTimezone } from "../../../hooks/useServerTimezone";
import { formatServerIsoDateTime } from "../../../utils/formatMessageTime";
import settings from "../BotClientSettings.module.less";
import { QuotaSection } from "./SettingsEnterpriseUsage";
import styles from "./SettingsEnterprise.module.less";

type Tab = "overview" | "members" | "usage";

const TABS = [
  { key: "overview", labelKey: "botSettings.enterprise.cloud.tabs.overview" },
  { key: "members", labelKey: "botSettings.enterprise.tabs.members" },
  { key: "usage", labelKey: "botSettings.enterprise.tabs.usage" },
] as const;

function credits(value: number, language: string): string {
  return value.toLocaleString(language, { maximumFractionDigits: 2 });
}

/** Load once per mount; ``undefined`` while loading, ``null`` after a failure. */
function useLoad<T>(load: () => Promise<T>): T | null | undefined {
  const [value, setValue] = useState<T | null | undefined>();
  useEffect(() => {
    let alive = true;
    load().then(
      (found) => alive && setValue(found),
      () => alive && setValue(null),
    );
    return () => {
      alive = false;
    };
  }, [load]);
  return value;
}

function depthsOf(directory: CloudDirectory): Map<string, number> {
  const parents = new Map(
    directory.departments.map((d) => [d.department_id, d.parent_id]),
  );
  const out = new Map<string, number>();
  for (const id of parents.keys()) {
    let depth = 0;
    let current = parents.get(id) ?? null;
    const seen = new Set([id]);
    while (current && parents.has(current) && !seen.has(current)) {
      seen.add(current);
      depth += 1;
      current = parents.get(current) ?? null;
    }
    out.set(id, depth);
  }
  return out;
}

function memberName(
  name: string | null,
  accountId: string,
  t: (key: string, data?: Record<string, unknown>) => string,
): string {
  return (
    name ||
    t("botSettings.enterprise.quota.notSignedIn", { id: accountId.slice(0, 8) })
  );
}

function CloudOverviewTab({ onOpen }: { onOpen: (tab: Tab) => void }) {
  const { t, i18n } = useTranslation();
  const timezone = useServerTimezone();
  const overview = useLoad<CloudOverview>(botEnterpriseCloudApi.overview);
  if (overview === null)
    return (
      <p className={settings.description}>
        {t("botSettings.enterprise.cloud.overviewFailed")}
      </p>
    );
  if (!overview) return <Spin />;
  const date = (iso: string | null) =>
    iso ? formatServerIsoDateTime(iso, timezone) : "—";
  const tiles = [
    {
      label: t("botSettings.enterprise.cloud.stats.members"),
      value: String(overview.members_active),
      hint: overview.members_suspended
        ? t("botSettings.enterprise.cloud.stats.suspended", {
            count: overview.members_suspended,
          })
        : t("botSettings.enterprise.cloud.stats.departments", {
            count: overview.departments,
          }),
      tab: "members" as Tab,
    },
    {
      label: t("botSettings.enterprise.cloud.stats.spent"),
      value: credits(overview.period_credits, i18n.language),
      hint: t("botSettings.enterprise.cloud.stats.since", {
        date: date(overview.period_start),
      }),
      tab: "usage" as Tab,
    },
    {
      label: t("botSettings.enterprise.cloud.stats.quotas"),
      value: String(overview.limited_members),
      hint: overview.blocked_members
        ? t("botSettings.enterprise.cloud.stats.blocked", {
            count: overview.blocked_members,
          })
        : t("botSettings.enterprise.cloud.stats.shared"),
      tab: "usage" as Tab,
    },
  ];
  return (
    <>
      <p className={settings.description}>
        {[
          overview.plan_name,
          overview.period_end &&
            t("botSettings.enterprise.cloud.renews", {
              date: date(overview.period_end),
            }),
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
      <div className={styles.stats}>
        {tiles.map((tile) => (
          <button
            key={tile.label}
            type="button"
            className={styles.stat}
            onClick={() => onOpen(tile.tab)}
          >
            <small>{tile.label}</small>
            <strong>{tile.value}</strong>
            <small>{tile.hint}</small>
          </button>
        ))}
      </div>
      {overview.near_limit.length > 0 && (
        <>
          <h3>{t("botSettings.enterprise.cloud.nearLimit")}</h3>
          <div className={settings.group}>
            {overview.near_limit.map((member) => (
              <div key={member.account_id} className={settings.row}>
                <span>{memberName(member.name, member.account_id, t)}</span>
                <small>
                  {t("botSettings.enterprise.cloud.remaining", {
                    credits: credits(member.credits, i18n.language),
                  })}
                </small>
              </div>
            ))}
          </div>
        </>
      )}
      <h3>{t("botSettings.enterprise.cloud.topSpenders")}</h3>
      <div className={settings.group}>
        {overview.top_spenders.length === 0 ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.cloud.noSpend")}
          </div>
        ) : (
          overview.top_spenders.map((member) => (
            <div key={member.account_id} className={settings.row}>
              <span>{memberName(member.name, member.account_id, t)}</span>
              <small>
                {t("botSettings.enterprise.cloud.credits", {
                  credits: credits(member.credits, i18n.language),
                })}
              </small>
            </div>
          ))
        )}
      </div>
    </>
  );
}

function CloudMembers() {
  const { t } = useTranslation();
  const directory = useLoad<CloudDirectory>(botEnterpriseCloudApi.directory);
  const [query, setQuery] = useState("");
  const [department, setDepartment] = useState<string | null>(null);

  const depths = useMemo(
    () => (directory ? depthsOf(directory) : new Map<string, number>()),
    [directory],
  );
  const names = useMemo(
    () =>
      new Map(
        (directory?.departments ?? []).map((d) => [d.department_id, d.name]),
      ),
    [directory],
  );

  if (directory === null)
    return (
      <p className={settings.description}>
        {t("botSettings.enterprise.members.loadFailed")}
      </p>
    );
  if (!directory) return <Spin />;
  const needle = query.trim().toLowerCase();
  const shown = directory.members.filter(
    (member) =>
      (!department || member.department_id === department) &&
      (!needle || (member.name ?? "").toLowerCase().includes(needle)),
  );
  return (
    <>
      <p className={settings.description}>
        {t("botSettings.enterprise.cloud.membersDescription")}
      </p>
      <h3>{t("botSettings.enterprise.members.departments")}</h3>
      <div className={settings.group}>
        {directory.departments.length === 0 ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.members.noDepartments")}
          </div>
        ) : (
          directory.departments.map((dept) => (
            <div
              key={dept.department_id}
              className={settings.row}
              style={{
                paddingLeft: 16 + 20 * (depths.get(dept.department_id) ?? 0),
              }}
            >
              <span>{dept.name}</span>
              <small>
                {t("botSettings.enterprise.members.memberCount", {
                  count: dept.member_count,
                })}
              </small>
            </div>
          ))
        )}
      </div>
      <h3>{t("botSettings.enterprise.members.members")}</h3>
      <div className={styles.toolbar}>
        <Input.Search
          allowClear
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t("botSettings.enterprise.cloud.searchMembers")}
          style={{ maxWidth: 240 }}
        />
        {directory.departments.length > 0 && (
          <Select
            allowClear
            value={department}
            onChange={(value) => setDepartment(value ?? null)}
            placeholder={t("botSettings.enterprise.cloud.allDepartments")}
            style={{ minWidth: 160 }}
            options={directory.departments.map((d) => ({
              value: d.department_id,
              label: d.name,
            }))}
          />
        )}
      </div>
      <div className={settings.group}>
        {shown.length === 0 ? (
          <div className={settings.row}>
            {t(
              directory.members.length === 0
                ? "botSettings.enterprise.cloud.noMembers"
                : "botSettings.enterprise.cloud.noMatch",
            )}
          </div>
        ) : (
          shown.map((member) => (
            <div key={member.account_id} className={settings.row}>
              <span>
                {memberName(member.name, member.account_id, t)}
                <small>
                  {[
                    member.department_id
                      ? names.get(member.department_id)
                      : t("botSettings.enterprise.members.noDepartment"),
                    t(`botSettings.enterprise.cloud.roles.${member.role}`, {
                      defaultValue: member.role,
                    }),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              <small>
                {t(`botSettings.enterprise.members.status.${member.status}`)}
              </small>
            </div>
          ))
        )}
      </div>
    </>
  );
}

/** This period's spend per department, from the quota report and the directory. */
function DepartmentSpend() {
  const { t, i18n } = useTranslation();
  const directory = useLoad<CloudDirectory>(botEnterpriseCloudApi.directory);
  const report = useLoad<EnterpriseQuotaReport>(botEnterpriseCloudApi.quota);
  if (directory === null || report === null)
    return (
      <p className={settings.description}>
        {t("botSettings.enterprise.quota.loadFailed")}
      </p>
    );
  if (!directory || !report) return <Spin />;
  const names = new Map(
    directory.departments.map((d) => [d.department_id, d.name]),
  );
  const totals = new Map<string, { credits: number; members: number }>();
  for (const member of report.members) {
    const key = member.department_id ?? "";
    const row = totals.get(key) ?? { credits: 0, members: 0 };
    row.credits += member.period_credits;
    row.members += 1;
    totals.set(key, row);
  }
  const rows = [...totals.entries()].sort(
    (a, b) => b[1].credits - a[1].credits,
  );
  return (
    <div className={settings.group}>
      {rows.length === 0 ? (
        <div className={settings.row}>
          {t("botSettings.enterprise.cloud.noSpend")}
        </div>
      ) : (
        rows.map(([key, row]) => (
          <div key={key || "-"} className={settings.row}>
            <span>
              {(key && names.get(key)) ||
                t("botSettings.enterprise.members.noDepartment")}
              <small>
                {t("botSettings.enterprise.members.memberCount", {
                  count: row.members,
                })}
              </small>
            </span>
            <small>
              {t("botSettings.enterprise.cloud.credits", {
                credits: credits(row.credits, i18n.language),
              })}
            </small>
          </div>
        ))
      )}
    </div>
  );
}

function CloudUsage() {
  const { t } = useTranslation();
  const [view, setView] = useState<"member" | "department">("member");
  return (
    <>
      <p className={settings.description}>
        {t("botSettings.enterprise.cloud.usageDescription")}
      </p>
      <div className={styles.toolbar}>
        <Segmented
          value={view}
          onChange={(value) => setView(value as "member" | "department")}
          options={[
            {
              value: "member",
              label: t("botSettings.enterprise.usage.groupBy.member"),
            },
            {
              value: "department",
              label: t("botSettings.enterprise.usage.groupBy.department"),
            },
          ]}
        />
      </div>
      {view === "member" ? (
        <QuotaSection api={botEnterpriseCloudApi} />
      ) : (
        <DepartmentSpend />
      )}
    </>
  );
}

/**
 * Shared cloud: an owner or admin of the company sees it at a glance and manages its
 * members, departments and quotas here. Everything is the company's Lynxce records, read
 * as the manager.
 */
export default function SettingsEnterpriseCloud() {
  const [active, setActive] = useState<Tab>("overview");
  return (
    <>
      <TabBar
        tabs={TABS}
        activeKey={active}
        onChange={(key) => setActive(key as Tab)}
        plain
      />
      {active === "overview" ? (
        <CloudOverviewTab onOpen={setActive} />
      ) : active === "members" ? (
        <CloudMembers />
      ) : (
        <CloudUsage />
      )}
    </>
  );
}
