import { Button, Spin, Tag } from "antd";
import { RefreshCw } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseApi,
  type EnterpriseDepartment,
  type EnterpriseMember,
  type MyEnterprise,
} from "../../../api/modules/botEnterprise";
import { message } from "@/utils/antdMessage";
import { modal } from "@/utils/antdModal";
import { apiErrorMessage, parseApiError } from "../../../utils/apiError";
import settings from "../BotClientSettings.module.less";
import styles from "./SettingsEnterprise.module.less";
import EnterpriseMemberPreview from "./EnterpriseMemberPreview";

interface Directory {
  me: MyEnterprise;
  departments: EnterpriseDepartment[];
  members: EnterpriseMember[];
}

/** How deep each department sits; a missing parent counts as a root. */
export function departmentDepths(
  departments: EnterpriseDepartment[],
): Map<string, number> {
  const byId = new Map(departments.map((d) => [d.department_id, d]));
  const depths = new Map<string, number>();
  for (const department of departments) {
    let depth = 0;
    let parent = department.parent_id;
    const seen = new Set<string>([department.department_id]);
    while (parent && byId.has(parent) && !seen.has(parent)) {
      seen.add(parent);
      depth += 1;
      parent = byId.get(parent)?.parent_id ?? null;
    }
    depths.set(department.department_id, depth);
  }
  return depths;
}

/** Enterprise instance: the company's departments and members, read from Lynxce or LDAP. */
export default function SettingsEnterpriseMembers() {
  const { t } = useTranslation();
  const [directory, setDirectory] = useState<Directory | null>(null);
  const [failed, setFailed] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [previewing, setPreviewing] = useState<{
    id: number;
    name: string;
  } | null>(null);

  const load = useCallback(async () => {
    try {
      const [me, departments, members] = await Promise.all([
        enterpriseApi.me(),
        enterpriseApi.departments(),
        enterpriseApi.members(),
      ]);
      setDirectory({ me, departments, members });
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const depths = useMemo(
    () => departmentDepths(directory?.departments ?? []),
    [directory],
  );
  const names = useMemo(
    () =>
      new Map(
        (directory?.departments ?? []).map((d) => [d.department_id, d.name]),
      ),
    [directory],
  );

  const sync = async (force = false) => {
    setSyncing(true);
    try {
      await enterpriseApi.sync({ force });
      await load();
      message.success(t("botSettings.enterprise.members.synced"));
    } catch (error) {
      if (
        !force &&
        parseApiError(error)?.code === "ENTERPRISE_DIRECTORY_MASS_LEAVE"
      ) {
        // Many leavers at once usually means a wrong base DN or filter, so
        // the admin confirms before anyone is signed out.
        modal.confirm({
          title: t("botSettings.enterprise.members.massLeaveTitle"),
          content: apiErrorMessage(
            error,
            t("botSettings.enterprise.members.syncFailed"),
            t,
          ),
          okText: t("botSettings.enterprise.members.massLeaveConfirm"),
          okButtonProps: { danger: true },
          cancelText: t("common.cancel"),
          onOk: () => sync(true),
        });
        return;
      }
      message.error(
        apiErrorMessage(
          error,
          t("botSettings.enterprise.members.syncFailed"),
          t,
        ),
      );
    } finally {
      setSyncing(false);
    }
  };

  if (!directory)
    return (
      <div className={settings.page}>
        <h2>{t("botSettings.enterprise.manageTitle")}</h2>
        {failed ? (
          <p className={settings.description}>
            {t("botSettings.enterprise.members.loadFailed")}
          </p>
        ) : (
          <Spin />
        )}
      </div>
    );

  const { me, departments, members } = directory;
  const ldap = me.directory === "ldap";
  return (
    <div className={`${settings.page} ${settings.wide}`}>
      <h2>{me.organization_name || t("botSettings.enterprise.manageTitle")}</h2>
      <p className={settings.description}>
        {t(
          ldap
            ? "botSettings.enterprise.members.descriptionLdap"
            : "botSettings.enterprise.members.description",
        )}
      </p>
      <div className={styles.actions}>
        <Button onClick={() => void sync()} loading={syncing}>
          <RefreshCw size={14} aria-hidden="true" />
          {t(
            ldap
              ? "botSettings.enterprise.members.syncLdap"
              : "botSettings.enterprise.members.sync",
          )}
        </Button>
      </div>

      <h3>{t("botSettings.enterprise.members.departments")}</h3>
      <div className={settings.group}>
        {departments.length === 0 ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.members.noDepartments")}
          </div>
        ) : (
          departments.map((department) => (
            <div
              key={department.department_id}
              className={settings.row}
              style={{
                paddingLeft:
                  16 + 20 * (depths.get(department.department_id) ?? 0),
              }}
            >
              <span>
                {department.name}
                {department.disabled && (
                  <Tag style={{ marginLeft: 8 }}>
                    {t("botSettings.enterprise.members.departmentDisabled")}
                  </Tag>
                )}
              </span>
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
        {members.length === 0 ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.members.noMembers")}
          </div>
        ) : (
          members.map((member) => (
            <div key={member.id} className={settings.row}>
              <span>
                {member.display_name || member.username}
                <small>
                  {[
                    member.department_id
                      ? names.get(member.department_id)
                      : t("botSettings.enterprise.members.noDepartment"),
                    member.role_name || member.role,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              <span className={styles.rowEnd}>
                <small>
                  {t(
                    `botSettings.enterprise.members.status.${member.employment_status}`,
                  )}
                </small>
                <Button
                  size="small"
                  type="link"
                  onClick={() =>
                    setPreviewing({
                      id: member.id,
                      name: member.display_name || member.username,
                    })
                  }
                >
                  {t("botSettings.enterprise.preview.open")}
                </Button>
              </span>
            </div>
          ))
        )}
      </div>
      <EnterpriseMemberPreview
        member={previewing}
        departments={departments}
        members={members}
        onClose={() => setPreviewing(null)}
      />
    </div>
  );
}
