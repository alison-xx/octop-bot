import { Button, Input, Popconfirm, Spin } from "antd";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseSecretsApi,
  type TeamSecret,
} from "../../../api/modules/botEnterprise";
import { useServerTimezone } from "../../../hooks/useServerTimezone";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import { formatServerDateTime } from "../../../utils/formatMessageTime";
import settings from "../BotClientSettings.module.less";

const K = "botSettings.enterprise.secrets";

/**
 * Enterprise instance: team secrets. Write-only environment variables that Bots' scripts on
 * this instance can read; nobody can read a value back here.
 */
export default function SettingsEnterpriseSecrets() {
  const { t } = useTranslation();
  const timeZone = useServerTimezone();
  const [secrets, setSecrets] = useState<TeamSecret[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setSecrets(await enterpriseSecretsApi.list());
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const save = async () => {
    const key = name.trim().toUpperCase();
    if (!key || !value) return;
    setBusy("save");
    try {
      await enterpriseSecretsApi.set(key, value);
      setName("");
      setValue("");
      await load();
      message.success(t(`${K}.saved`, { name: key }));
    } catch (error) {
      message.error(apiErrorMessage(error, t(`${K}.saveFailed`), t));
    } finally {
      setBusy(null);
    }
  };

  const remove = async (key: string) => {
    setBusy(key);
    try {
      await enterpriseSecretsApi.remove(key);
      await load();
    } catch (error) {
      message.error(apiErrorMessage(error, t(`${K}.saveFailed`), t));
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <h3>{t(`${K}.title`)}</h3>
      <p className={settings.description}>{t(`${K}.description`)}</p>
      {!secrets ? (
        failed ? (
          <p className={settings.description}>{t(`${K}.loadFailed`)}</p>
        ) : (
          <Spin />
        )
      ) : (
        <div className={settings.group}>
          {secrets.length === 0 ? (
            <div className={settings.row}>{t(`${K}.none`)}</div>
          ) : (
            secrets.map((s) => (
              <div key={s.name} className={settings.row}>
                <span>
                  <code>{s.name}</code>
                  <small>
                    {t(`${K}.updated`, {
                      time: formatServerDateTime(s.updated_at, timeZone),
                    })}
                  </small>
                </span>
                <span>
                  <Button onClick={() => setName(s.name)}>
                    {t(`${K}.replace`)}
                  </Button>{" "}
                  <Popconfirm
                    title={t(`${K}.deleteConfirm`, { name: s.name })}
                    okText={t(`${K}.delete`)}
                    cancelText={t("botSettings.enterprise.rules.cancel")}
                    onConfirm={() => void remove(s.name)}
                  >
                    <Button danger loading={busy === s.name}>
                      {t(`${K}.delete`)}
                    </Button>
                  </Popconfirm>
                </span>
              </div>
            ))
          )}
        </div>
      )}
      <div className={settings.row}>
        <Input
          style={{ maxWidth: 220 }}
          value={name}
          placeholder={t(`${K}.name`)}
          aria-label={t(`${K}.name`)}
          onChange={(e) => setName(e.target.value.toUpperCase())}
        />
        <Input.Password
          style={{ maxWidth: 320 }}
          value={value}
          autoComplete="new-password"
          placeholder={t(`${K}.value`)}
          aria-label={t(`${K}.value`)}
          onChange={(e) => setValue(e.target.value)}
        />
        <Button
          type="primary"
          disabled={!name.trim() || !value}
          loading={busy === "save"}
          onClick={() => void save()}
        >
          {t(`${K}.save`)}
        </Button>
      </div>
    </>
  );
}
