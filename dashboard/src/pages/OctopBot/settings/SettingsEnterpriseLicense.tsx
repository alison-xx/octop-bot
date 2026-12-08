import { useEffect, useState } from "react";
import { Alert, Button, Input, Spin } from "antd";
import { BadgeCheck, KeyRound, TriangleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  enterpriseLicenseApi,
  type EnterpriseLicense,
} from "../../../api/modules/enterpriseLicense";
import { useServerTimezone } from "../../../hooks/useServerTimezone";
import { apiErrorMessage } from "../../../utils/apiError";
import settings from "../BotClientSettings.module.less";
import styles from "./SettingsEnterprise.module.less";

/** Private enterprise deployment: seats in use, the license term, and installing a license. */
export default function SettingsEnterpriseLicense() {
  const { t } = useTranslation();
  const timeZone = useServerTimezone();
  const [license, setLicense] = useState<EnterpriseLicense | null>();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let mounted = true;
    enterpriseLicenseApi
      .get()
      .then((value) => mounted && setLicense(value))
      .catch((e) => {
        if (!mounted) return;
        setLicense(null);
        setError(apiErrorMessage(e, t("octopBot.failed"), t));
      });
    return () => {
      mounted = false;
    };
  }, [t]);

  const install = async () => {
    setBusy(true);
    setError("");
    setSaved(false);
    try {
      setLicense(await enterpriseLicenseApi.install(text));
      setText("");
      setSaved(true);
    } catch (e) {
      setError(apiErrorMessage(e, t("octopBot.failed"), t));
    } finally {
      setBusy(false);
    }
  };

  if (license === undefined) return <Spin />;
  const date = (sec: number | null) =>
    sec ? new Date(sec * 1000).toLocaleDateString(undefined, { timeZone }) : "";
  const warn =
    !license ||
    license.state !== "valid" ||
    license.seats_used >= license.seat_limit;
  const Icon = warn ? TriangleAlert : BadgeCheck;
  return (
    <section aria-labelledby="enterprise-license-title">
      <h3 id="enterprise-license-title">
        {t("botSettings.enterprise.license.title")}
      </h3>
      {license && (
        <div
          className={`${settings.group} ${styles.status}`}
          data-warn={warn || undefined}
        >
          <Icon size={20} aria-hidden="true" />
          <span>
            <strong>
              {t(`botSettings.enterprise.license.state.${license.state}`, {
                customer: license.customer ?? "",
              })}
            </strong>
            <small>
              {t("botSettings.enterprise.license.seats", {
                used: license.seats_used,
                limit: license.seat_limit,
              })}
              {license.seats_used >= license.seat_limit &&
                " " + t("botSettings.enterprise.license.seatsFull")}
            </small>
            {license.kind && (
              <small>
                {license.expires_at
                  ? t(
                      license.state === "valid"
                        ? "botSettings.enterprise.license.expires"
                        : "botSettings.enterprise.license.graceEnds",
                      {
                        date: date(
                          license.state === "valid"
                            ? license.expires_at
                            : license.grace_ends_at,
                        ),
                        days: license.grace_days,
                      },
                    )
                  : t("botSettings.enterprise.license.perpetual")}
              </small>
            )}
          </span>
        </div>
      )}
      {error && <Alert type="error" message={error} showIcon />}
      {saved && (
        <Alert
          type="success"
          message={t("botSettings.enterprise.license.installed")}
          showIcon
        />
      )}
      <label htmlFor="enterprise-license-text" className={styles.licenseLabel}>
        <KeyRound size={16} aria-hidden="true" />
        {t("botSettings.enterprise.license.paste")}
      </label>
      <Input.TextArea
        id="enterprise-license-text"
        value={text}
        rows={3}
        spellCheck={false}
        placeholder="OCTOPLIC1.…"
        onChange={(e) => setText(e.target.value)}
      />
      <Button
        type="primary"
        className={styles.licenseInstall}
        loading={busy}
        disabled={!text.trim()}
        onClick={() => void install()}
      >
        {t("botSettings.enterprise.license.install")}
      </Button>
    </section>
  );
}
