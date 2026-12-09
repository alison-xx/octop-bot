import { Button, Modal, Popconfirm, Select, Spin, Switch } from "antd";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseConnectorsApi,
  type AdoptableConnector,
  type AssignmentRule,
  type EnterpriseConnector,
} from "../../../api/modules/botEnterprise";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import settings from "../BotClientSettings.module.less";
import EnterpriseRulesEditor, { rulesComplete } from "./EnterpriseRulesEditor";

const K = "botSettings.enterprise.connectors";

function summary(
  rules: AssignmentRule[],
  t: (key: string, data?: Record<string, unknown>) => string,
): string {
  // Unlike a model, a company connector with no rule reaches nobody.
  if (!rules.some((r) => r.mode !== "denied")) return t(`${K}.nobody`);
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

/**
 * Enterprise instance: the company's connectors. A manager connects one with the company's
 * account on their own connector page, hands it to the company here, then sets who gets it.
 * Members use it and never see its credentials.
 */
export default function SettingsEnterpriseConnectors() {
  const { t } = useTranslation();
  const [connectors, setConnectors] = useState<EnterpriseConnector[] | null>(
    null,
  );
  const [mine, setMine] = useState<AdoptableConnector[]>([]);
  const [failed, setFailed] = useState(false);
  const [picked, setPicked] = useState<string | undefined>();
  const [editing, setEditing] = useState<EnterpriseConnector | null>(null);
  const [draft, setDraft] = useState<AssignmentRule[]>([]);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await enterpriseConnectorsApi.list();
      setConnectors(data.connectors);
      setMine(data.mine);
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const run = async (key: string, action: () => Promise<unknown>) => {
    setBusy(key);
    try {
      await action();
      await load();
      return true;
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("botSettings.enterprise.rules.saveFailed"), t),
      );
      return false;
    } finally {
      setBusy(null);
    }
  };

  const adopt = async () => {
    if (!picked) return;
    if (await run("adopt", () => enterpriseConnectorsApi.adopt(picked))) {
      setPicked(undefined);
      message.success(t(`${K}.adopted`));
    }
  };

  const saveRules = async () => {
    if (!editing) return;
    const id = editing.instance_id;
    if (await run(id, () => enterpriseConnectorsApi.setRules(id, draft))) {
      setEditing(null);
      message.success(t("botSettings.enterprise.rules.saved"));
    }
  };

  return (
    <div className={`${settings.page} ${settings.wide}`}>
      <h2>{t(`${K}.title`)}</h2>
      <p className={settings.description}>{t(`${K}.description`)}</p>
      {!connectors ? (
        failed ? (
          <p className={settings.description}>{t(`${K}.loadFailed`)}</p>
        ) : (
          <Spin />
        )
      ) : (
        <>
          <div className={settings.group}>
            {connectors.length === 0 ? (
              <div className={settings.row}>{t(`${K}.none`)}</div>
            ) : (
              connectors.map((c) => (
                <div key={c.instance_id} className={settings.row}>
                  <span>
                    {c.display_name}
                    <small>
                      {c.kind} ·{" "}
                      {t(`${K}.maintainer`, {
                        name: c.maintainer_name ?? `#${c.maintainer_user_id}`,
                      })}{" "}
                      · {summary(c.rules, t)}
                    </small>
                    <small>
                      <Switch
                        size="small"
                        checked={c.status === "active"}
                        loading={busy === `enable:${c.instance_id}`}
                        aria-label={t(`${K}.enabled`)}
                        onChange={(on) =>
                          void run(`enable:${c.instance_id}`, () =>
                            enterpriseConnectorsApi.setEnabled(
                              c.instance_id,
                              on,
                            ),
                          )
                        }
                      />{" "}
                      {t(`${K}.enabled`)}
                    </small>
                  </span>
                  <span>
                    <Button
                      onClick={() => {
                        setEditing(c);
                        setDraft(c.rules);
                      }}
                    >
                      {t(`${K}.who`)}
                    </Button>{" "}
                    <Popconfirm
                      title={t(`${K}.releaseConfirm`)}
                      okText={t(`${K}.release`)}
                      cancelText={t("botSettings.enterprise.rules.cancel")}
                      onConfirm={() =>
                        void run(`release:${c.instance_id}`, () =>
                          enterpriseConnectorsApi.release(c.instance_id),
                        )
                      }
                    >
                      <Button loading={busy === `release:${c.instance_id}`}>
                        {t(`${K}.release`)}
                      </Button>
                    </Popconfirm>
                  </span>
                </div>
              ))
            )}
          </div>
          <h3>{t(`${K}.addTitle`)}</h3>
          <p className={settings.description}>{t(`${K}.addHint`)}</p>
          {mine.length === 0 ? (
            <p className={settings.description}>{t(`${K}.noneOfMine`)}</p>
          ) : (
            <div className={settings.row}>
              <Select
                style={{ minWidth: 260 }}
                value={picked}
                placeholder={t(`${K}.pick`)}
                onChange={setPicked}
                options={mine.map((m) => ({
                  value: m.instance_id,
                  label: `${m.display_name} (${m.kind})`,
                }))}
              />
              <Button
                type="primary"
                disabled={!picked}
                loading={busy === "adopt"}
                onClick={() => void adopt()}
              >
                {t(`${K}.adopt`)}
              </Button>
            </div>
          )}
        </>
      )}
      <Modal
        open={editing !== null}
        title={t(`${K}.rulesTitle`, { name: editing?.display_name ?? "" })}
        okText={t("botSettings.enterprise.rules.save")}
        cancelText={t("botSettings.enterprise.rules.cancel")}
        okButtonProps={{
          disabled: !rulesComplete(draft),
          loading: editing !== null && busy === editing.instance_id,
        }}
        onOk={() => void saveRules()}
        onCancel={() => setEditing(null)}
        width={640}
        destroyOnHidden
      >
        <p className={settings.description} style={{ margin: "0 0 12px" }}>
          {t(`${K}.rulesHint`)}
        </p>
        <EnterpriseRulesEditor
          resourceType="connector"
          rules={draft}
          onChange={setDraft}
          closed
        />
      </Modal>
    </div>
  );
}
