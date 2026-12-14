import { Spin } from "antd";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import TabBar from "../../../components/TabLabel/TabBar";
import {
  botEnterpriseCloudApi,
  type CloudDirectory,
} from "../../../api/modules/botEnterprise";
import settings from "../BotClientSettings.module.less";
import { QuotaSection } from "./SettingsEnterpriseUsage";

type Tab = "members" | "usage";

const TABS = [
  { key: "members", labelKey: "botSettings.enterprise.tabs.members" },
  { key: "usage", labelKey: "botSettings.enterprise.tabs.usage" },
] as const;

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

function CloudMembers() {
  const { t } = useTranslation();
  const [directory, setDirectory] = useState<CloudDirectory | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    botEnterpriseCloudApi.directory().then(
      (found) => alive && setDirectory(found),
      () => alive && setFailed(true),
    );
    return () => {
      alive = false;
    };
  }, []);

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

  if (failed)
    return (
      <p className={settings.description}>
        {t("botSettings.enterprise.members.loadFailed")}
      </p>
    );
  if (!directory) return <Spin />;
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
          directory.departments.map((department) => (
            <div
              key={department.department_id}
              className={settings.row}
              style={{
                paddingLeft:
                  16 + 20 * (depths.get(department.department_id) ?? 0),
              }}
            >
              <span>{department.name}</span>
              <small>
                {t("botSettings.enterprise.members.memberCount", {
                  count: department.member_count,
                })}
              </small>
            </div>
          ))
        )}
      </div>
      <h3>{t("botSettings.enterprise.members.members")}</h3>
      <div className={settings.group}>
        {directory.members.length === 0 ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.cloud.noMembers")}
          </div>
        ) : (
          directory.members.map((member) => (
            <div key={member.account_id} className={settings.row}>
              <span>
                {member.name ||
                  t("botSettings.enterprise.quota.notSignedIn", {
                    id: member.account_id.slice(0, 8),
                  })}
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

/**
 * Shared cloud: an owner or admin of the company manages its members, departments and
 * quotas here. Everything is the company's Lynxce records, read as the manager.
 */
export default function SettingsEnterpriseCloud() {
  const { t } = useTranslation();
  const [active, setActive] = useState<Tab>("members");
  return (
    <>
      <TabBar
        tabs={TABS}
        activeKey={active}
        onChange={(key) => setActive(key as Tab)}
        plain
      />
      {active === "members" ? (
        <CloudMembers />
      ) : (
        <>
          <p className={settings.description}>
            {t("botSettings.enterprise.cloud.usageDescription")}
          </p>
          <QuotaSection api={botEnterpriseCloudApi} />
        </>
      )}
    </>
  );
}
