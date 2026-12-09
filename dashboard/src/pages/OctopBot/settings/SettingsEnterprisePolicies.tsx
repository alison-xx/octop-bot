import { Button, Checkbox, InputNumber, Select, Spin, Switch } from "antd";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterprisePoliciesApi,
  type EffectivePolicies,
  type PolicyEntry,
  type PolicyKeyInfo,
  type PolicyScope,
  type PolicyValue,
} from "../../../api/modules/botEnterprisePolicies";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import settings from "../BotClientSettings.module.less";
import { ROLES, useChoices } from "./EnterpriseRulesEditor";
import styles from "./SettingsEnterprise.module.less";

const SCOPES: PolicyScope[] = ["org", "department", "group", "role", "user"];

/** i18n path segment for a policy key (``bots.max`` → ``bots_max``). */
export const policySlug = (key: string) => key.replace(/\./g, "_");

type Draft = Record<string, { value: PolicyValue; locked: boolean }>;

function PolicyControl({
  info,
  value,
  onChange,
}: {
  info: PolicyKeyInfo;
  value: PolicyValue;
  onChange: (value: PolicyValue) => void;
}) {
  const { t } = useTranslation();
  const slug = policySlug(info.key);
  const label = t(`botSettings.enterprise.policies.keys.${slug}.title`);
  if (info.type === "bool")
    return (
      <Switch
        checked={value === true}
        aria-label={label}
        onChange={(on) => onChange(on)}
      />
    );
  if (info.type === "enum")
    return (
      <Select
        aria-label={label}
        value={value as string}
        style={{ minWidth: 140 }}
        options={info.options.map((o) => ({
          value: o,
          label: t(`botSettings.enterprise.policies.keys.${slug}.options.${o}`),
        }))}
        onChange={(next: string) => onChange(next)}
      />
    );
  const unlimited = value === null;
  return (
    <span className={styles.policyValue}>
      {info.type === "int" ? (
        <InputNumber
          aria-label={label}
          min={info.minimum ?? 0}
          max={info.maximum ?? undefined}
          precision={0}
          disabled={unlimited}
          value={unlimited ? undefined : (value as number)}
          onChange={(next) => onChange(typeof next === "number" ? next : 0)}
        />
      ) : (
        <Select
          aria-label={label}
          mode="tags"
          disabled={unlimited}
          style={{ minWidth: 220 }}
          value={unlimited ? [] : (value as string[])}
          placeholder={t(
            `botSettings.enterprise.policies.keys.${slug}.placeholder`,
          )}
          onChange={(next: string[]) => onChange(next)}
          open={false}
        />
      )}
      <Checkbox
        checked={unlimited}
        onChange={(e) =>
          onChange(e.target.checked ? null : info.type === "int" ? 0 : [])
        }
      >
        {t("botSettings.enterprise.policies.unlimited")}
      </Checkbox>
    </span>
  );
}

/** Enterprise instance: company policies per scope, and how they land on one member. */
export default function SettingsEnterprisePolicies() {
  const { t } = useTranslation();
  const choices = useChoices();
  const [catalog, setCatalog] = useState<PolicyKeyInfo[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [scope, setScope] = useState<PolicyScope>("org");
  const [scopeId, setScopeId] = useState("");
  const [draft, setDraft] = useState<Draft>({});
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [previewUser, setPreviewUser] = useState<string | undefined>();
  const [preview, setPreview] = useState<EffectivePolicies | null>(null);

  useEffect(() => {
    enterprisePoliciesApi.catalog().then(setCatalog, () => setFailed(true));
  }, []);

  const ready = scope === "org" || scopeId !== "";

  const load = useCallback(async () => {
    if (!ready) {
      setDraft({});
      return;
    }
    setLoading(true);
    try {
      const got = await enterprisePoliciesApi.get(scope, scopeId);
      setDraft(
        Object.fromEntries(
          got.policies.map((p) => [
            p.key,
            { value: p.value, locked: p.locked },
          ]),
        ),
      );
    } catch (error) {
      message.error(
        apiErrorMessage(
          error,
          t("botSettings.enterprise.policies.loadFailed"),
          t,
        ),
      );
    } finally {
      setLoading(false);
    }
  }, [ready, scope, scopeId, t]);

  useEffect(() => {
    void load();
  }, [load]);

  const loadPreview = useCallback(async (userId: string | undefined) => {
    setPreviewUser(userId);
    setPreview(userId ? await enterprisePoliciesApi.effective(userId) : null);
  }, []);

  const keys = useMemo(
    () => (catalog ?? []).filter((k) => scope === "org" || !k.org_only),
    [catalog, scope],
  );

  const save = async () => {
    setSaving(true);
    try {
      const entries: PolicyEntry[] = keys
        .filter((k) => k.key in draft)
        .map((k) => ({ key: k.key, ...draft[k.key] }));
      await enterprisePoliciesApi.save(scope, scopeId, entries);
      message.success(t("botSettings.enterprise.policies.saved"));
      await load();
      if (previewUser) await loadPreview(previewUser);
    } catch (error) {
      message.error(
        apiErrorMessage(
          error,
          t("botSettings.enterprise.policies.saveFailed"),
          t,
        ),
      );
    } finally {
      setSaving(false);
    }
  };

  if (failed)
    return (
      <p className={styles.rulesEmpty}>
        {t("botSettings.enterprise.policies.loadFailed")}
      </p>
    );
  if (!catalog) return <Spin />;

  const roleOptions = ROLES.map((role) => ({
    value: role,
    label: t(`botSettings.enterprise.rules.roles.${role}`),
  }));
  const scopeName = (type: string | null, id: string | null) => {
    if (!type) return t("botSettings.enterprise.policies.fromDefault");
    const kind = t(`botSettings.enterprise.rules.subjects.${type}`);
    if (type === "org") return kind;
    const list =
      type === "role"
        ? roleOptions
        : choices[type as "department" | "group" | "user"] ?? [];
    return `${kind} · ${list.find((o) => o.value === id)?.label ?? id}`;
  };
  const shown = (info: PolicyKeyInfo, value: PolicyValue) => {
    const slug = policySlug(info.key);
    if (value === null) return t("botSettings.enterprise.policies.unlimited");
    if (typeof value === "boolean")
      return t(`botSettings.enterprise.policies.${value ? "on" : "off"}`);
    if (info.type === "enum")
      return t(`botSettings.enterprise.policies.keys.${slug}.options.${value}`);
    return Array.isArray(value) ? value.join("、") || "—" : String(value);
  };

  return (
    <>
      <p className={styles.rulesEmpty}>
        {t("botSettings.enterprise.policies.intro")}
      </p>
      <div className={`${styles.rule} ${styles.policyScope}`}>
        <Select
          aria-label={t("botSettings.enterprise.policies.scope")}
          value={scope}
          style={{ width: 120 }}
          options={SCOPES.map((s) => ({
            value: s,
            label: t(`botSettings.enterprise.rules.subjects.${s}`),
          }))}
          onChange={(next: PolicyScope) => {
            setScope(next);
            setScopeId("");
          }}
        />
        {scope !== "org" && (
          <Select
            aria-label={t("botSettings.enterprise.rules.who")}
            showSearch
            optionFilterProp="label"
            value={scopeId || undefined}
            placeholder={t("botSettings.enterprise.rules.pick")}
            style={{ flex: 1, minWidth: 160 }}
            options={scope === "role" ? roleOptions : choices[scope]}
            onChange={(next: string) => setScopeId(next)}
          />
        )}
      </div>
      {ready && (
        <Spin spinning={loading}>
          <div className={settings.group}>
            {keys.map((info) => {
              const slug = policySlug(info.key);
              const entry = draft[info.key];
              return (
                <div key={info.key} className={settings.row}>
                  <span>
                    {t(`botSettings.enterprise.policies.keys.${slug}.title`)}
                    <small>
                      {t(`botSettings.enterprise.policies.keys.${slug}.text`)}
                      {info.ceiling &&
                        ` ${t("botSettings.enterprise.policies.ceilingHint")}`}
                    </small>
                  </span>
                  <span className={styles.policyValue}>
                    <Checkbox
                      checked={entry !== undefined}
                      onChange={(e) => {
                        const next = { ...draft };
                        if (e.target.checked)
                          next[info.key] = {
                            value: info.default,
                            locked: false,
                          };
                        else delete next[info.key];
                        setDraft(next);
                      }}
                    >
                      {t("botSettings.enterprise.policies.setHere")}
                    </Checkbox>
                    {entry !== undefined && (
                      <>
                        <PolicyControl
                          info={info}
                          value={entry.value}
                          onChange={(value) =>
                            setDraft({
                              ...draft,
                              [info.key]: { ...entry, value },
                            })
                          }
                        />
                        <Checkbox
                          checked={entry.locked}
                          onChange={(e) =>
                            setDraft({
                              ...draft,
                              [info.key]: {
                                ...entry,
                                locked: e.target.checked,
                              },
                            })
                          }
                        >
                          {t("botSettings.enterprise.policies.lock")}
                        </Checkbox>
                      </>
                    )}
                    {entry === undefined && (
                      <small>
                        {t("botSettings.enterprise.policies.inherit")}
                      </small>
                    )}
                  </span>
                </div>
              );
            })}
          </div>
          <Button type="primary" loading={saving} onClick={save}>
            {t("botSettings.enterprise.policies.save")}
          </Button>
        </Spin>
      )}
      <h3 className={styles.policyHeading}>
        {t("botSettings.enterprise.policies.previewTitle")}
      </h3>
      <Select
        aria-label={t("botSettings.enterprise.policies.previewPick")}
        showSearch
        allowClear
        optionFilterProp="label"
        value={previewUser}
        placeholder={t("botSettings.enterprise.policies.previewPick")}
        style={{ width: 260 }}
        options={choices.user}
        onChange={(next?: string) => {
          loadPreview(next).catch(() => setPreview(null));
        }}
      />
      {preview && (
        <div className={settings.group}>
          {!preview.applies && (
            <p className={styles.rulesEmpty}>
              {t("botSettings.enterprise.policies.notBound")}
            </p>
          )}
          {preview.policies.map((item) => {
            const info = catalog.find((k) => k.key === item.key);
            if (!info) return null;
            return (
              <div key={item.key} className={settings.row}>
                <span>
                  {t(
                    `botSettings.enterprise.policies.keys.${policySlug(
                      item.key,
                    )}.title`,
                  )}
                  <small>
                    {t("botSettings.enterprise.policies.from", {
                      scope: scopeName(item.source_type, item.source_id),
                    })}
                    {item.locked_by &&
                      ` · ${t("botSettings.enterprise.policies.lockedBy", {
                        scope: scopeName(...splitScope(item.locked_by)),
                      })}`}
                  </small>
                </span>
                <span>{shown(info, item.value)}</span>
              </div>
            );
          })}
        </div>
      )}
    </>
  );
}

function splitScope(value: string): [string, string] {
  const at = value.indexOf(":");
  return [value.slice(0, at), value.slice(at + 1)];
}
