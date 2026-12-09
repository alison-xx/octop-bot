import { Button, InputNumber, Select, Spin, Switch } from "antd";
import { Copy, Link2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseApi,
  type EnterpriseDepartment,
} from "../../../api/modules/botEnterprise";
import {
  enterpriseJoinApi,
  type JoinLink,
  type JoinRequest,
} from "../../../api/modules/botEnterpriseJoin";
import { useServerTimezone } from "../../../hooks/useServerTimezone";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage, isNotFoundApiError } from "../../../utils/apiError";
import { formatServerDateTime } from "../../../utils/formatMessageTime";
import settings from "../BotClientSettings.module.less";
import styles from "./SettingsEnterprise.module.less";

/** Enterprise instance with a local directory: invite links and accounts waiting to join. */
export default function SettingsEnterpriseInvites() {
  const { t } = useTranslation();
  const timeZone = useServerTimezone();
  const [links, setLinks] = useState<JoinLink[] | null>(null);
  const [waiting, setWaiting] = useState<JoinRequest[]>([]);
  const [external, setExternal] = useState(false);
  const [departments, setDepartments] = useState<EnterpriseDepartment[]>([]);
  const [approval, setApproval] = useState(true);
  const [departmentId, setDepartmentId] = useState<string | undefined>();
  const [days, setDays] = useState(7);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      const [nextLinks, nextWaiting] = await Promise.all([
        enterpriseJoinApi.links(),
        enterpriseJoinApi.requests(),
      ]);
      setLinks(nextLinks);
      setWaiting(nextWaiting);
    } catch (error) {
      // A Lynxce-hosted instance: Lynxce admits members.
      if (isNotFoundApiError(error)) setExternal(true);
      setLinks([]);
    }
  }, []);

  useEffect(() => {
    void load();
    enterpriseApi.departments().then(setDepartments, () => undefined);
  }, [load]);

  const copy = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      message.success(t("botSettings.enterprise.invites.copied"));
    } catch {
      message.info(url);
    }
  };

  const create = async () => {
    setCreating(true);
    try {
      const link = await enterpriseJoinApi.create({
        require_approval: approval,
        department_id: departmentId ?? null,
        expires_in_days: days,
      });
      await copy(link.url);
      await load();
    } catch (error) {
      message.error(
        apiErrorMessage(
          error,
          t("botSettings.enterprise.invites.createFailed"),
          t,
        ),
      );
    } finally {
      setCreating(false);
    }
  };

  const decide = async (userId: number, approve: boolean) => {
    setBusy(userId);
    try {
      if (approve) await enterpriseJoinApi.approve(userId);
      else await enterpriseJoinApi.reject(userId);
      message.success(
        t(
          approve
            ? "botSettings.enterprise.invites.approved"
            : "botSettings.enterprise.invites.rejected",
        ),
      );
      await load();
    } catch (error) {
      message.error(
        apiErrorMessage(
          error,
          t("botSettings.enterprise.invites.decideFailed"),
          t,
        ),
      );
    } finally {
      setBusy(null);
    }
  };

  const stop = async (id: number) => {
    try {
      await enterpriseJoinApi.disable(id);
      await load();
    } catch (error) {
      message.error(
        apiErrorMessage(
          error,
          t("botSettings.enterprise.invites.createFailed"),
          t,
        ),
      );
    }
  };

  const departmentName = (id: string | null) =>
    departments.find((d) => d.department_id === id)?.name;

  if (links === null)
    return (
      <div className={settings.page}>
        <Spin />
      </div>
    );

  if (external)
    return (
      <div className={settings.page}>
        <h2>{t("botSettings.enterprise.invites.title")}</h2>
        <p className={settings.description}>
          {t("botSettings.enterprise.invites.external")}
        </p>
      </div>
    );

  return (
    <div className={`${settings.page} ${settings.wide}`}>
      <h2>{t("botSettings.enterprise.invites.title")}</h2>
      <p className={settings.description}>
        {t("botSettings.enterprise.invites.description")}
      </p>

      <h3>{t("botSettings.enterprise.invites.waiting")}</h3>
      <div className={settings.group}>
        {waiting.length === 0 ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.invites.noneWaiting")}
          </div>
        ) : (
          waiting.map((item) => (
            <div key={item.user_id} className={settings.row}>
              <span>
                {item.display_name || item.username}
                <small>
                  {[
                    item.username,
                    item.email,
                    departmentName(item.department_id),
                    formatServerDateTime(item.created_at, timeZone),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              <span className={styles.rule}>
                <Button
                  type="primary"
                  loading={busy === item.user_id}
                  onClick={() => decide(item.user_id, true)}
                >
                  {t("botSettings.enterprise.invites.approve")}
                </Button>
                <Button
                  danger
                  disabled={busy === item.user_id}
                  onClick={() => decide(item.user_id, false)}
                >
                  {t("botSettings.enterprise.invites.reject")}
                </Button>
              </span>
            </div>
          ))
        )}
      </div>

      <h3>{t("botSettings.enterprise.invites.links")}</h3>
      <div className={styles.filters}>
        <span className={styles.rule}>
          <Switch
            checked={approval}
            onChange={setApproval}
            aria-label={t("botSettings.enterprise.invites.requireApproval")}
          />
          {t("botSettings.enterprise.invites.requireApproval")}
        </span>
        <Select
          allowClear
          value={departmentId}
          onChange={setDepartmentId}
          placeholder={t("botSettings.enterprise.invites.noDepartment")}
          aria-label={t("botSettings.enterprise.invites.department")}
          options={departments.map((d) => ({
            value: d.department_id,
            label: d.name,
          }))}
          style={{ minWidth: 160 }}
        />
        <InputNumber
          min={1}
          max={90}
          value={days}
          onChange={(value) => setDays(Number(value) || 7)}
          addonAfter={t("botSettings.enterprise.invites.days")}
          aria-label={t("botSettings.enterprise.invites.expires")}
        />
        <Button type="primary" loading={creating} onClick={create}>
          <Link2 size={14} aria-hidden="true" />
          {t("botSettings.enterprise.invites.create")}
        </Button>
      </div>
      <div className={settings.group}>
        {links.length === 0 ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.invites.noLinks")}
          </div>
        ) : (
          links.map((link) => (
            <div key={link.id} className={settings.row}>
              <span>
                {link.url}
                <small>
                  {[
                    t(`botSettings.enterprise.invites.status.${link.status}`),
                    link.require_approval
                      ? t("botSettings.enterprise.invites.needsApproval")
                      : t("botSettings.enterprise.invites.open"),
                    departmentName(link.department_id),
                    t("botSettings.enterprise.invites.used", {
                      count: link.use_count,
                    }),
                    formatServerDateTime(link.expires_at, timeZone),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              <span className={styles.rule}>
                <Button
                  onClick={() => copy(link.url)}
                  aria-label={t("botSettings.enterprise.invites.copy")}
                >
                  <Copy size={14} aria-hidden="true" />
                </Button>
                {link.status === "active" && (
                  <Button onClick={() => stop(link.id)}>
                    {t("botSettings.enterprise.invites.stop")}
                  </Button>
                )}
              </span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
