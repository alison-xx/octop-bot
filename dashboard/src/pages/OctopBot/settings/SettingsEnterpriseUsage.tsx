import { Button, Checkbox, InputNumber, Segmented, Select, Spin } from "antd";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseUsageApi,
  type EnterpriseQuotaReport,
  type EnterpriseMemberQuota,
  type EnterpriseUsageReport,
  type UsageGroupBy,
} from "../../../api/modules/botEnterprise";
import { useCurrentUser } from "../../../hooks/useCurrentUser";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import { userCanKey } from "../../../utils/permissions";
import settings from "../BotClientSettings.module.less";
import styles from "./SettingsEnterprise.module.less";

const GROUPS: UsageGroupBy[] = ["member", "department", "bot", "model"];
const WINDOWS = ["today", "last_7d", "last_30d"] as const;

function amount(value: number, language: string): string {
  return value.toLocaleString(language, { maximumFractionDigits: 2 });
}

/** One member's quota line: their limit and what they have used. */
export function quotaLine(
  member: EnterpriseMemberQuota,
  t: (key: string, data?: Record<string, unknown>) => string,
  language: string,
): string {
  if (member.role === "owner") return t("botSettings.enterprise.quota.owner");
  if (member.monthly_credits === null)
    return [
      t("botSettings.enterprise.quota.shared"),
      t("botSettings.enterprise.quota.spent", {
        used: amount(member.period_credits, language),
      }),
    ].join(" · ");
  if (member.monthly_credits === 0)
    return t("botSettings.enterprise.quota.blocked");
  return t("botSettings.enterprise.quota.used", {
    used: amount(member.used_credits, language),
    limit: amount(member.monthly_credits, language),
  });
}

function UsageSection() {
  const { t, i18n } = useTranslation();
  const [groupBy, setGroupBy] = useState<UsageGroupBy>("member");
  const [window, setWindow] = useState<string>("last_30d");
  const [report, setReport] = useState<EnterpriseUsageReport | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    setReport(null);
    enterpriseUsageApi.usage(groupBy, window).then(
      (r) => {
        if (alive) {
          setReport(r);
          setFailed(false);
        }
      },
      () => alive && setFailed(true),
    );
    return () => {
      alive = false;
    };
  }, [groupBy, window]);

  return (
    <>
      <h3>{t("botSettings.enterprise.usage.title")}</h3>
      <p className={settings.description}>
        {t("botSettings.enterprise.usage.description")}
      </p>
      <div className={styles.toolbar}>
        <Segmented
          value={groupBy}
          onChange={(value) => setGroupBy(value as UsageGroupBy)}
          options={GROUPS.map((g) => ({
            value: g,
            label: t(`botSettings.enterprise.usage.groupBy.${g}`),
          }))}
        />
        <Select
          value={window}
          onChange={setWindow}
          style={{ minWidth: 120 }}
          options={WINDOWS.map((w) => ({
            value: w,
            label: t(`botSettings.enterprise.usage.windows.${w}`),
          }))}
        />
      </div>
      <div className={settings.group}>
        {failed ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.usage.loadFailed")}
          </div>
        ) : !report ? (
          <div className={settings.row}>
            <Spin size="small" />
          </div>
        ) : report.groups.length === 0 ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.usage.empty")}
          </div>
        ) : (
          report.groups.map((group) => (
            <div key={group.key ?? "-"} className={settings.row}>
              <span>
                {group.name || t("botSettings.enterprise.usage.none")}
                <small>
                  {t("botSettings.enterprise.usage.row", {
                    turns: group.chat_turns,
                    calls: group.model_calls,
                  })}
                </small>
              </span>
              <small>
                {t("botSettings.enterprise.usage.tokens", {
                  tokens: amount(group.total_tokens, i18n.language),
                })}
              </small>
            </div>
          ))
        )}
      </div>
    </>
  );
}

export interface QuotaApi {
  quota: () => Promise<EnterpriseQuotaReport>;
  setQuota: (
    accountIds: string[],
    monthlyCredits: number | null,
  ) => Promise<{ updated: string[]; refused: string[] }>;
}

/** Members' monthly quotas; the shared cloud passes its own endpoints. */
export function QuotaSection({ api = enterpriseUsageApi }: { api?: QuotaApi }) {
  const { t, i18n } = useTranslation();
  const [report, setReport] = useState<EnterpriseQuotaReport | null>(null);
  const [failed, setFailed] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [credits, setCredits] = useState<number | null>(1000);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      setReport(await api.quota());
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  const apply = async (monthly: number | null) => {
    setSaving(true);
    try {
      const result = await api.setQuota(picked, monthly);
      if (result.updated.length)
        message.success(
          t("botSettings.enterprise.quota.saved", {
            count: result.updated.length,
          }),
        );
      if (result.refused.length)
        message.warning(
          t("botSettings.enterprise.quota.refused", {
            count: result.refused.length,
          }),
        );
      setPicked([]);
      await load();
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("botSettings.enterprise.quota.saveFailed"), t),
      );
    } finally {
      setSaving(false);
    }
  };

  const toggle = (id: string, on: boolean) =>
    setPicked((now) => (on ? [...now, id] : now.filter((x) => x !== id)));

  return (
    <>
      <h3>{t("botSettings.enterprise.quota.title")}</h3>
      <p className={settings.description}>
        {t("botSettings.enterprise.quota.description")}
      </p>
      <div className={settings.group}>
        {failed ? (
          <div className={settings.row}>
            {t("botSettings.enterprise.quota.loadFailed")}
          </div>
        ) : !report ? (
          <div className={settings.row}>
            <Spin size="small" />
          </div>
        ) : (
          report.members.map((member) => (
            <div key={member.account_id} className={settings.row}>
              <Checkbox
                disabled={member.role === "owner"}
                checked={picked.includes(member.account_id)}
                onChange={(e) => toggle(member.account_id, e.target.checked)}
              >
                {member.name ||
                  t("botSettings.enterprise.quota.notSignedIn", {
                    id: member.account_id.slice(0, 8),
                  })}
              </Checkbox>
              <small>{quotaLine(member, t, i18n.language)}</small>
            </div>
          ))
        )}
      </div>
      {picked.length > 0 && (
        <div className={styles.toolbar}>
          <span>
            {t("botSettings.enterprise.quota.selected", {
              count: picked.length,
            })}
          </span>
          <InputNumber
            min={0}
            max={100000000}
            value={credits}
            onChange={(value) => setCredits(value)}
            aria-label={t("botSettings.enterprise.quota.credits")}
            addonAfter={t("botSettings.enterprise.quota.credits")}
          />
          <Button
            type="primary"
            loading={saving}
            disabled={credits === null}
            onClick={() => void apply(credits)}
          >
            {t("botSettings.enterprise.quota.apply")}
          </Button>
          <Button loading={saving} onClick={() => void apply(null)}>
            {t("botSettings.enterprise.quota.share")}
          </Button>
        </div>
      )}
    </>
  );
}

/** Enterprise instance: usage by member, department, Bot or model, and members' quotas. */
export default function SettingsEnterpriseUsage({
  quotas,
}: {
  /** Quotas are Lynxce's: a private deployment has none. */
  quotas: boolean;
}) {
  const { t } = useTranslation();
  const user = useCurrentUser();
  const canUsage = !user || userCanKey(user, "org.usage");
  const canQuota = quotas && (!user || userCanKey(user, "org.quota"));
  return (
    <div className={`${settings.page} ${settings.wide}`}>
      <h2>{t("botSettings.enterprise.tabs.usage")}</h2>
      {canUsage && <UsageSection />}
      {canQuota && <QuotaSection />}
    </div>
  );
}
