import { Button, Popconfirm, Select, Spin } from "antd";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseApi,
  type EnterpriseDepartment,
  type EnterpriseMember,
} from "../../../api/modules/botEnterprise";
import {
  enterpriseHandoverApi,
  type HandoverList,
  type HandoverRecord,
} from "../../../api/modules/botEnterpriseHandover";
import { useServerTimezone } from "../../../hooks/useServerTimezone";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import { formatServerDateTime } from "../../../utils/formatMessageTime";
import settings from "../BotClientSettings.module.less";
import styles from "./SettingsEnterprise.module.less";

const memberName = (m: { display_name: string | null; username: string }) =>
  m.display_name || m.username;

/** Members who left: hand their Bots, knowledge bases and tasks to a colleague, or archive. */
export default function SettingsEnterpriseHandover() {
  const { t } = useTranslation();
  const timeZone = useServerTimezone();
  const [data, setData] = useState<HandoverList | null>(null);
  const [members, setMembers] = useState<EnterpriseMember[]>([]);
  const [departments, setDepartments] = useState<EnterpriseDepartment[]>([]);
  const [recipient, setRecipient] = useState<Record<number, number>>({});
  const [busy, setBusy] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await enterpriseHandoverApi.list());
    } catch (error) {
      message.error(
        apiErrorMessage(
          error,
          t("botSettings.enterprise.handover.loadFailed"),
          t,
        ),
      );
      setData({ pending: [], done: [], archive_days: 90 });
    }
  }, [t]);

  useEffect(() => {
    void load();
    enterpriseApi.members().then(setMembers, () => undefined);
    enterpriseApi.departments().then(setDepartments, () => undefined);
  }, [load]);

  const active = members.filter(
    (m) => m.employment_status === "active" && !m.disabled,
  );
  const nameOf = (id: number | null) => {
    const m = members.find((x) => x.id === id);
    return m ? memberName(m) : String(id ?? "");
  };
  const departmentName = (id: string | null) =>
    departments.find((d) => d.department_id === id)?.name;

  const handOver = async (userId: number, to: number | null) => {
    setBusy(userId);
    try {
      await enterpriseHandoverApi.handOver(userId, to);
      message.success(
        t(
          to === null
            ? "botSettings.enterprise.handover.archived"
            : "botSettings.enterprise.handover.done",
        ),
      );
      await load();
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("botSettings.enterprise.handover.failed"), t),
      );
    } finally {
      setBusy(null);
    }
  };

  const recordStatus = (r: HandoverRecord) => {
    if (r.cancelled_at) return t("botSettings.enterprise.handover.cancelled");
    if (r.purged_at) return t("botSettings.enterprise.handover.purged");
    return t("botSettings.enterprise.handover.purgeAt", {
      date: formatServerDateTime(r.purge_after, timeZone),
    });
  };

  if (data === null)
    return (
      <div className={settings.page}>
        <Spin />
      </div>
    );

  return (
    <div className={`${settings.page} ${settings.wide}`}>
      <h2>{t("botSettings.enterprise.handover.title")}</h2>
      <p className={settings.description}>
        {t("botSettings.enterprise.handover.description", {
          days: data.archive_days,
        })}
      </p>

      <h3>{t("botSettings.enterprise.handover.pending")}</h3>
      <div className={settings.group}>
        {data.pending.length === 0 ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.handover.nonePending")}
          </div>
        ) : (
          data.pending.map((leaver) => (
            <div key={leaver.user_id} className={settings.row}>
              <span>
                {memberName(leaver)}
                <small>
                  {[
                    leaver.username,
                    departmentName(leaver.department_id),
                    t("botSettings.enterprise.handover.counts", {
                      bots: leaver.bots,
                      kbs: leaver.knowledge_bases,
                      tasks: leaver.cron_jobs,
                    }),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              <span className={styles.rule}>
                <Select
                  showSearch
                  optionFilterProp="label"
                  value={recipient[leaver.user_id]}
                  onChange={(value: number) =>
                    setRecipient((prev) => ({
                      ...prev,
                      [leaver.user_id]: value,
                    }))
                  }
                  placeholder={t("botSettings.enterprise.handover.recipient")}
                  aria-label={t("botSettings.enterprise.handover.recipient")}
                  options={active.map((m) => ({
                    value: m.id,
                    label: memberName(m),
                  }))}
                  style={{ minWidth: 160 }}
                />
                <Button
                  type="primary"
                  disabled={recipient[leaver.user_id] === undefined}
                  loading={busy === leaver.user_id}
                  onClick={() =>
                    handOver(leaver.user_id, recipient[leaver.user_id])
                  }
                >
                  {t("botSettings.enterprise.handover.handOver")}
                </Button>
                <Popconfirm
                  title={t("botSettings.enterprise.handover.archiveConfirm", {
                    days: data.archive_days,
                  })}
                  onConfirm={() => handOver(leaver.user_id, null)}
                >
                  <Button disabled={busy === leaver.user_id}>
                    {t("botSettings.enterprise.handover.archive")}
                  </Button>
                </Popconfirm>
              </span>
            </div>
          ))
        )}
      </div>

      <h3>{t("botSettings.enterprise.handover.history")}</h3>
      <div className={settings.group}>
        {data.done.length === 0 ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.handover.noHistory")}
          </div>
        ) : (
          data.done.map((r) => (
            <div key={r.handover_id} className={settings.row}>
              <span>
                {r.to_user_id === null
                  ? t("botSettings.enterprise.handover.archivedRow", {
                      from: r.from_username,
                    })
                  : t("botSettings.enterprise.handover.toRow", {
                      from: r.from_username,
                      to: nameOf(r.to_user_id),
                    })}
                <small>
                  {[
                    formatServerDateTime(r.created_at, timeZone),
                    t("botSettings.enterprise.handover.counts", {
                      bots: r.bots.length,
                      kbs: r.knowledge_bases.length,
                      tasks: r.cron_jobs,
                    }),
                    recordStatus(r),
                  ].join(" · ")}
                </small>
              </span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
