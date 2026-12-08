import { Button, Select, Spin } from "antd";
import { Download } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseApi,
  type EnterpriseDepartment,
  type EnterpriseMember,
} from "../../../api/modules/botEnterprise";
import {
  AUDIT_CATEGORIES,
  enterpriseAuditApi,
  type AuditCategory,
  type AuditFilters,
  type AuditItem,
} from "../../../api/modules/botEnterpriseAudit";
import { useCurrentUser } from "../../../hooks/useCurrentUser";
import { useServerTimezone } from "../../../hooks/useServerTimezone";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import { formatServerDateTime } from "../../../utils/formatMessageTime";
import { userCan } from "../../../utils/permissions";
import settings from "../BotClientSettings.module.less";
import SettingsEnterpriseDataSwitches from "./SettingsEnterpriseDataSwitches";
import styles from "./SettingsEnterprise.module.less";

const RANGES = ["7", "30", "90", "all"] as const;
type Range = (typeof RANGES)[number];

/** A short line describing what a row did, without the raw JSON. */
export function auditDetail(item: AuditItem): string {
  if (item.category === "bot_action" && item.payload) {
    try {
      const data = JSON.parse(item.payload) as Record<string, unknown>;
      return [data.bot_name, data.tool, data.target, data.status]
        .filter((part) => typeof part === "string" && part)
        .join(" · ");
    } catch {
      return item.target ?? "";
    }
  }
  return item.target ?? "";
}

function since(range: Range): number | undefined {
  if (range === "all") return undefined;
  return Math.floor(Date.now() / 1000) - Number(range) * 86400;
}

function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * Enterprise instance: the company's data switches, then (with org.audit) the audit log by
 * category, person, department and time, with export. A member with only org.policies sees the
 * switches alone.
 */
export default function SettingsEnterpriseAudit() {
  const { t } = useTranslation();
  const user = useCurrentUser();
  if (user && !userCan(user, "org.audit"))
    return (
      <div className={settings.page}>
        <h2>{t("botSettings.enterprise.switches.title")}</h2>
        <SettingsEnterpriseDataSwitches />
      </div>
    );
  return <AuditLog />;
}

function AuditLog() {
  const { t } = useTranslation();
  const timeZone = useServerTimezone();
  const [categories, setCategories] = useState<AuditCategory[]>([]);
  const [actor, setActor] = useState<string | undefined>();
  const [departmentId, setDepartmentId] = useState<string | undefined>();
  const [range, setRange] = useState<Range>("30");
  const [items, setItems] = useState<AuditItem[] | null>(null);
  const [next, setNext] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState<"csv" | "json" | null>(null);
  const [departments, setDepartments] = useState<EnterpriseDepartment[]>([]);
  const [members, setMembers] = useState<EnterpriseMember[]>([]);

  const filters = useMemo<AuditFilters>(
    () => ({ categories, actor, departmentId, since: since(range) }),
    [categories, actor, departmentId, range],
  );

  useEffect(() => {
    // The directory is optional here: without org.members the filters just list less.
    enterpriseApi.departments().then(setDepartments, () => undefined);
    enterpriseApi.members().then(setMembers, () => undefined);
  }, []);

  // Only the latest request may touch the list: a slow answer for older filters is dropped.
  const generation = useRef(0);

  const load = useCallback(
    async (beforeId?: number) => {
      const mine = ++generation.current;
      setLoading(true);
      try {
        const page = await enterpriseAuditApi.list(filters, beforeId);
        if (mine !== generation.current) return;
        setItems((current) =>
          beforeId && current ? [...current, ...page.items] : page.items,
        );
        setNext(page.next_before_id);
      } catch (error) {
        if (mine !== generation.current) return;
        message.error(
          apiErrorMessage(
            error,
            t("botSettings.enterprise.audit.loadFailed"),
            t,
          ),
        );
        if (!beforeId) setItems([]);
      } finally {
        if (mine === generation.current) setLoading(false);
      }
    },
    [filters, t],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const exportAs = async (format: "csv" | "json") => {
    setExporting(format);
    try {
      const blob = await enterpriseAuditApi.export(filters, format);
      download(blob, `audit.${format}`);
    } catch (error) {
      message.error(
        apiErrorMessage(
          error,
          t("botSettings.enterprise.audit.exportFailed"),
          t,
        ),
      );
    } finally {
      setExporting(null);
    }
  };

  return (
    <div className={`${settings.page} ${settings.wide}`}>
      <h2>{t("botSettings.enterprise.audit.title")}</h2>
      <p className={settings.description}>
        {t("botSettings.enterprise.audit.description")}
      </p>
      <SettingsEnterpriseDataSwitches />
      <div className={styles.filters}>
        <Select
          mode="multiple"
          allowClear
          value={categories}
          onChange={setCategories}
          placeholder={t("botSettings.enterprise.audit.allCategories")}
          aria-label={t("botSettings.enterprise.audit.category")}
          options={AUDIT_CATEGORIES.map((key) => ({
            value: key,
            label: t(`botSettings.enterprise.audit.categories.${key}`),
          }))}
          style={{ minWidth: 200 }}
        />
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          value={actor}
          onChange={setActor}
          placeholder={t("botSettings.enterprise.audit.allMembers")}
          aria-label={t("botSettings.enterprise.audit.member")}
          options={members.map((member) => ({
            value: member.username,
            label: member.display_name || member.username,
          }))}
          style={{ minWidth: 160 }}
        />
        <Select
          allowClear
          value={departmentId}
          onChange={setDepartmentId}
          placeholder={t("botSettings.enterprise.audit.allDepartments")}
          aria-label={t("botSettings.enterprise.audit.department")}
          options={departments.map((department) => ({
            value: department.department_id,
            label: department.name,
          }))}
          style={{ minWidth: 160 }}
        />
        <Select
          value={range}
          onChange={setRange}
          aria-label={t("botSettings.enterprise.audit.range")}
          options={RANGES.map((key) => ({
            value: key,
            label: t(`botSettings.enterprise.audit.ranges.${key}`),
          }))}
          style={{ minWidth: 120 }}
        />
        <Button
          onClick={() => exportAs("csv")}
          loading={exporting === "csv"}
          disabled={exporting !== null}
        >
          <Download size={14} aria-hidden="true" />
          {t("botSettings.enterprise.audit.exportCsv")}
        </Button>
        <Button
          onClick={() => exportAs("json")}
          loading={exporting === "json"}
          disabled={exporting !== null}
        >
          {t("botSettings.enterprise.audit.exportJson")}
        </Button>
      </div>

      <div className={settings.group}>
        {items === null ? (
          <div className={settings.row}>
            <Spin />
          </div>
        ) : items.length === 0 ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.audit.empty")}
          </div>
        ) : (
          items.map((item) => (
            <div key={item.id} className={settings.row}>
              <span>
                {item.actor_name || item.actor || "—"}
                <small>
                  {[
                    item.category &&
                      t(
                        `botSettings.enterprise.audit.categories.${item.category}`,
                      ),
                    item.action,
                    auditDetail(item),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              <small>
                {[item.department_name, formatServerDateTime(item.ts, timeZone)]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
            </div>
          ))
        )}
      </div>
      {next !== null && (
        <div className={styles.actions}>
          <Button onClick={() => load(next)} loading={loading}>
            {t("botSettings.enterprise.audit.more")}
          </Button>
        </div>
      )}
    </div>
  );
}
