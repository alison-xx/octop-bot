import { Button, Checkbox, Modal, Spin } from "antd";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseDistributionApi,
  type AssignmentRule,
  type EnterpriseExpert,
  type LockablePart,
} from "../../../api/modules/botEnterprise";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import settings from "../BotClientSettings.module.less";
import EnterpriseRulesEditor, { rulesComplete } from "./EnterpriseRulesEditor";
import { ruleSummary } from "./SettingsEnterpriseModels";

const PARTS: LockablePart[] = ["persona", "skills"];

/** Enterprise instance: who gets each company Bot, what members cannot change, and pushes. */
export default function SettingsEnterpriseBots() {
  const { t } = useTranslation();
  const [experts, setExperts] = useState<EnterpriseExpert[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [editing, setEditing] = useState<EnterpriseExpert | null>(null);
  const [draft, setDraft] = useState<AssignmentRule[]>([]);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setExperts(await enterpriseDistributionApi.experts());
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const save = async () => {
    if (!editing) return;
    setSaving(true);
    try {
      await enterpriseDistributionApi.save(
        "expert_template",
        editing.id,
        draft,
      );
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

  const toggleLock = async (
    expert: EnterpriseExpert,
    part: LockablePart,
    on: boolean,
  ) => {
    const next = on
      ? [...expert.locked_fields, part]
      : expert.locked_fields.filter((p) => p !== part);
    setBusy(expert.id);
    try {
      const updated = await enterpriseDistributionApi.setLocks(expert.id, next);
      setExperts((list) =>
        list ? list.map((e) => (e.id === updated.id ? updated : e)) : list,
      );
      message.success(t("botSettings.enterprise.bots.locksSaved"));
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("botSettings.enterprise.rules.saveFailed"), t),
      );
    } finally {
      setBusy(null);
    }
  };

  const push = async (expert: EnterpriseExpert) => {
    setBusy(expert.id);
    try {
      const result = await enterpriseDistributionApi.push(expert.id);
      message.success(t("botSettings.enterprise.bots.pushed", result));
      await load();
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("botSettings.enterprise.bots.pushFailed"), t),
      );
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className={`${settings.page} ${settings.wide}`}>
      <h2>{t("botSettings.enterprise.bots.title")}</h2>
      <p className={settings.description}>
        {t("botSettings.enterprise.bots.description")}
      </p>
      {!experts ? (
        failed ? (
          <p className={settings.description}>
            {t("botSettings.enterprise.bots.loadFailed")}
          </p>
        ) : (
          <Spin />
        )
      ) : (
        <div className={settings.group}>
          {experts.length === 0 ? (
            <div className={settings.row}>
              {t("botSettings.enterprise.bots.none")}
            </div>
          ) : (
            experts.map((expert) => (
              <div key={expert.id} className={settings.row}>
                <span>
                  {expert.name}
                  <small>
                    {t("botSettings.enterprise.bots.version", {
                      version: expert.version,
                    })}{" "}
                    · {ruleSummary(expert.rules, t)} ·{" "}
                    {t("botSettings.enterprise.bots.installs", {
                      installed: expert.installed,
                      current: expert.current,
                    })}
                  </small>
                  <small>
                    {t("botSettings.enterprise.bots.locks")}:{" "}
                    {PARTS.map((part) => (
                      <Checkbox
                        key={part}
                        checked={expert.locked_fields.includes(part)}
                        disabled={busy === expert.id}
                        onChange={(e) =>
                          void toggleLock(expert, part, e.target.checked)
                        }
                      >
                        {t(`botSettings.enterprise.bots.lock.${part}`)}
                      </Checkbox>
                    ))}
                  </small>
                </span>
                <span>
                  <Button
                    onClick={() => {
                      setEditing(expert);
                      setDraft(expert.rules);
                    }}
                  >
                    {t("botSettings.enterprise.bots.edit")}
                  </Button>{" "}
                  <Button
                    loading={busy === expert.id}
                    onClick={() => void push(expert)}
                  >
                    {t("botSettings.enterprise.bots.push")}
                  </Button>
                </span>
              </div>
            ))
          )}
        </div>
      )}
      <p className={settings.description}>
        {t("botSettings.enterprise.bots.lockHint")}
      </p>
      <Modal
        open={editing !== null}
        title={t("botSettings.enterprise.bots.editTitle", {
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
          {t("botSettings.enterprise.bots.editHint")}
        </p>
        <EnterpriseRulesEditor
          resourceType="expert_template"
          rules={draft}
          onChange={setDraft}
        />
      </Modal>
    </div>
  );
}
