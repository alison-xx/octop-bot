import { Button, Checkbox, Modal, Spin } from "antd";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseComputersApi,
  type MemberComputer,
} from "../../../api/modules/botEnterprisePolicies";
import { useServerTimezone } from "../../../hooks/useServerTimezone";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import { formatServerDateTime } from "../../../utils/formatMessageTime";
import settings from "../BotClientSettings.module.less";
import styles from "./SettingsEnterprise.module.less";

const T = "botSettings.enterprise.computers";

/** Enterprise instance: members' cloud computers, paused or deleted in bulk. */
export default function SettingsEnterpriseComputers() {
  const { t } = useTranslation();
  const timeZone = useServerTimezone();
  const [rows, setRows] = useState<MemberComputer[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setRows(await enterpriseComputersApi.list());
    } catch (error) {
      message.error(apiErrorMessage(error, t(`${T}.loadFailed`)));
      setRows([]);
    }
  }, [t]);

  useEffect(() => {
    void load();
  }, [load]);

  const run = async (action: "pause" | "delete") => {
    setBusy(true);
    try {
      const result = await enterpriseComputersApi.run(action, picked);
      if (result.failed.length)
        message.warning(
          t(`${T}.partly`, {
            done: result.done.length,
            failed: result.failed.length,
          }),
        );
      else
        message.success(t(`${T}.${action}Done`, { count: result.done.length }));
      setPicked([]);
      await load();
    } catch (error) {
      message.error(apiErrorMessage(error, t(`${T}.failed`)));
    } finally {
      setBusy(false);
    }
  };

  const confirmDelete = () =>
    Modal.confirm({
      title: t(`${T}.deleteTitle`, { count: picked.length }),
      content: t(`${T}.deleteText`),
      okText: t(`${T}.delete`),
      okButtonProps: { danger: true },
      onOk: () => run("delete"),
    });

  if (rows === null) return <Spin />;
  const all = rows.map((row) => row.agent_id);
  return (
    <>
      <p className={styles.rulesEmpty}>{t(`${T}.intro`)}</p>
      <div className={styles.rule}>
        <Checkbox
          checked={picked.length > 0 && picked.length === all.length}
          indeterminate={picked.length > 0 && picked.length < all.length}
          disabled={!rows.length}
          onChange={(e) => setPicked(e.target.checked ? all : [])}
        >
          {t(`${T}.all`)}
        </Checkbox>
        <Button
          disabled={!picked.length}
          loading={busy}
          onClick={() => void run("pause")}
        >
          {t(`${T}.pause`)}
        </Button>
        <Button
          danger
          disabled={!picked.length}
          loading={busy}
          onClick={confirmDelete}
        >
          {t(`${T}.delete`)}
        </Button>
      </div>
      <div className={settings.group}>
        {rows.length === 0 ? (
          <div className={settings.row}>{t(`${T}.empty`)}</div>
        ) : (
          rows.map((row) => (
            <div key={row.agent_id} className={settings.row}>
              <Checkbox
                checked={picked.includes(row.agent_id)}
                onChange={(e) =>
                  setPicked((now) =>
                    e.target.checked
                      ? [...now, row.agent_id]
                      : now.filter((id) => id !== row.agent_id),
                  )
                }
              >
                <span>
                  {row.username} · {row.bot_name}
                  <small>
                    {t(`${T}.state.${row.state}`)}
                    {row.running_since
                      ? " · " +
                        t(`${T}.since`, {
                          time: formatServerDateTime(
                            row.running_since,
                            timeZone,
                          ),
                        })
                      : ""}
                  </small>
                </span>
              </Checkbox>
            </div>
          ))
        )}
      </div>
    </>
  );
}
