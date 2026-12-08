import { Button, Modal, Spin } from "antd";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseDistributionApi,
  type AssignmentRule,
  type EnterpriseModel,
} from "../../../api/modules/botEnterprise";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import settings from "../BotClientSettings.module.less";
import EnterpriseRulesEditor, { rulesComplete } from "./EnterpriseRulesEditor";

/** One line on who gets a model under its rules. */
export function ruleSummary(
  rules: AssignmentRule[],
  t: (key: string, data?: Record<string, unknown>) => string,
): string {
  if (rules.length === 0) return t("botSettings.enterprise.models.open");
  const pushed = rules.find(
    (r) => r.mode === "required" || r.mode === "default",
  );
  const parts = [
    t("botSettings.enterprise.models.rules", { count: rules.length }),
  ];
  if (pushed)
    parts.push(t(`botSettings.enterprise.models.pushed.${pushed.mode}`));
  return parts.join(" · ");
}

/** Enterprise instance: which members may use which model, and the company's default. */
export default function SettingsEnterpriseModels() {
  const { t } = useTranslation();
  const [models, setModels] = useState<EnterpriseModel[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [editing, setEditing] = useState<EnterpriseModel | null>(null);
  const [draft, setDraft] = useState<AssignmentRule[]>([]);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      setModels(await enterpriseDistributionApi.models());
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const open = (model: EnterpriseModel) => {
    setEditing(model);
    setDraft(model.rules);
  };

  const save = async () => {
    if (!editing) return;
    setSaving(true);
    try {
      await enterpriseDistributionApi.save("model", editing.key, draft);
      setEditing(null);
      await load();
      message.success(t("botSettings.enterprise.rules.saved"));
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("botSettings.enterprise.rules.saveFailed"), t),
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className={`${settings.page} ${settings.wide}`}>
      <h2>{t("botSettings.enterprise.models.title")}</h2>
      <p className={settings.description}>
        {t("botSettings.enterprise.models.description")}
      </p>
      {!models ? (
        failed ? (
          <p className={settings.description}>
            {t("botSettings.enterprise.models.loadFailed")}
          </p>
        ) : (
          <Spin />
        )
      ) : (
        <div className={settings.group}>
          {models.length === 0 ? (
            <div className={settings.row}>
              {t("botSettings.enterprise.models.none")}
            </div>
          ) : (
            models.map((model) => (
              <div key={model.key} className={settings.row}>
                <span>
                  {model.name}
                  <small>
                    {model.key} · {ruleSummary(model.rules, t)}
                  </small>
                </span>
                <Button onClick={() => open(model)}>
                  {t("botSettings.enterprise.models.edit")}
                </Button>
              </div>
            ))
          )}
        </div>
      )}
      <Modal
        open={editing !== null}
        title={t("botSettings.enterprise.models.editTitle", {
          name: editing?.name ?? "",
        })}
        okText={t("botSettings.enterprise.rules.save")}
        cancelText={t("botSettings.enterprise.rules.cancel")}
        okButtonProps={{ disabled: !rulesComplete(draft), loading: saving }}
        onOk={save}
        onCancel={() => setEditing(null)}
        width={640}
        destroyOnHidden
      >
        <p className={settings.description} style={{ margin: "0 0 12px" }}>
          {t("botSettings.enterprise.models.editHint")}
        </p>
        <EnterpriseRulesEditor
          resourceType="model"
          rules={draft}
          onChange={setDraft}
        />
      </Modal>
    </div>
  );
}
