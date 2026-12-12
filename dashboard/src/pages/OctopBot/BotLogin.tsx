import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Alert, Button, Input, Modal, Spin } from "antd";
import {
  ArrowRight,
  Building2,
  Cloud,
  ExternalLink,
  MonitorSmartphone,
  Server,
  UsersRound,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { authApi } from "../../api/modules/auth";
import { botCloudComputerApi } from "../../api/modules/botCloudComputer";
import { setAuthToken } from "../../api/request";
import {
  BOT_HOME,
  THEME_LOCAL_LOGIN,
  cloudLoginUrl,
  loginDestination,
} from "../../utils/botClientRoute";
import { isOctopTheme } from "../../utils/desktopBridge";
import { CLOUD_LOGIN } from "../../api/modules/botWebLogin";
import lynxceLogo from "../../assets/providers/lynxce.png";
import { apiErrorMessage, parseApiError } from "../../utils/apiError";
import mascot from "../../assets/avatars/octop-mascot.webp";
import { BotLoginBind, useBotLoginSocial } from "./BotLoginSocial";
import LoginPage from "../Login";
import LynxceSignInForm from "./LynxceSignInForm";
import BotLoginPreview from "./BotLoginPreview";
import { CrewTicker, LoginMascot } from "./BotStartHero";
import styles from "./BotLogin.module.less";

type Mode = "loading" | "lynxce" | "browser" | "password" | "unavailable";

/**
 * Bot web build sign-in: Lynxce accounts. An instance set up earlier with a local
 * password asks for that password once, to bind the Lynxce account to its owner.
 * A private enterprise deployment has no Lynxce sign-in: its accounts use a password,
 * the company directory (LDAP) or single sign-on, through the standard sign-in form.
 * A Lynxce-hosted company instance signs members in through the company's Lynxce
 * application in the browser (``sign_in: ["lynxce_browser"]``).
 */
export default function BotLogin() {
  return isOctopTheme() ? (
    <PreviewLogin card={<ThemeLoginCard />} startOpen={false} />
  ) : (
    <LynxceLogin />
  );
}

function LynxceLogin() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [mode, setMode] = useState<Mode>("loading");
  const [legacy, setLegacy] = useState(false);
  const [cloud, setCloud] = useState(false);
  useEffect(() => {
    let mounted = true;
    Promise.all([
      authApi.getAuthStatus(),
      authApi.getLynxceIdentityStatus(),
      botCloudComputerApi.serverInfo().catch(() => null),
    ])
      .then(async ([status, lynxce, info]) => {
        if (!mounted) return;
        if (info?.sign_in.includes("lynxce_browser")) {
          setMode("browser");
          return;
        }
        if (status.setup_required) {
          navigate("/setup", { replace: true });
          return;
        }
        if (!lynxce.enabled) {
          const info = await botCloudComputerApi.serverInfo().catch(() => null);
          if (mounted)
            setMode(
              info?.sign_in.includes("password") ? "password" : "unavailable",
            );
          return;
        }
        setCloud(lynxce.cloud === true);
        setLegacy(lynxce.legacy_owner === true);
        setMode("lynxce");
      })
      .catch(() => mounted && setMode("unavailable"));
    return () => {
      mounted = false;
    };
  }, [navigate]);

  if (mode === "loading")
    return (
      <main className={styles.page}>
        <Spin aria-label={t("common.loading")} />
      </main>
    );
  if (mode === "password") return <LoginPage />;
  const card = <LoginCard mode={mode} legacy={legacy} cloud={cloud} />;
  if (!cloud) return <main className={styles.page}>{card}</main>;
  // Octop Bot cloud: every Lynxce account signs in to an account of its own.
  return (
    <PreviewLogin
      card={card}
      startOpen={
        new URLSearchParams(window.location.hash.slice(1)).has("provider") ||
        !!sessionStorage.getItem("octop.cloud.web.login.v1")
      }
    />
  );
}

/** The demo workspace, with the sign-in card in a dialog above it. */
function PreviewLogin({
  card,
  startOpen,
}: {
  card: ReactNode;
  startOpen: boolean;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(startOpen);
  const trigger = useRef<HTMLElement | null>(null);
  return (
    <>
      <BotLoginPreview
        onUse={() => {
          trigger.current =
            document.activeElement instanceof HTMLElement
              ? document.activeElement
              : null;
          setOpen(true);
        }}
        modalOpen={open}
      />
      {open && (
        <Modal
          open
          centered
          width={900}
          className={styles.modal}
          rootClassName={styles.modalRoot}
          footer={null}
          title={
            <span className={styles.srOnly}>{t("botWebLogin.title")}</span>
          }
          onCancel={() => {
            setOpen(false);
            requestAnimationFrame(
              () => trigger.current?.focus({ preventScroll: true }),
            );
          }}
        >
          {card}
        </Modal>
      )}
    </>
  );
}

function LoginCard({
  mode,
  legacy,
  cloud,
}: {
  mode: Exclude<Mode, "loading" | "password">;
  legacy: boolean;
  cloud: boolean;
}) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const mounted = useRef(true);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const [legacyPassword, setLegacyPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const locale = i18n.language.startsWith("zh") ? "zh" : "en";
  const signedIn = (token: string) => {
    if (!mounted.current) return;
    setAuthToken(token);
    navigate(loginDestination(BOT_HOME), { replace: true });
  };
  const social = useBotLoginSocial(cloud, locale, signedIn, busy);
  /** Resolves with the error when sign-in failed (shown here, inspected by the form). */
  const lynxceSignIn = async (
    attempt: () => Promise<{ access_token: string }>,
  ): Promise<unknown> => {
    if (busy || social.waiting) return;
    social.clear();
    setBusy(true);
    setError("");
    try {
      signedIn((await attempt()).access_token);
    } catch (e) {
      if (!mounted.current) return;
      if (parseApiError(e)?.code !== "LYNXCE_SIGNUP_PASSWORD_REQUIRED")
        setError(apiErrorMessage(e, t("octopBot.failed"), t));
      return e;
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className={styles.split} aria-labelledby="bot-login-title">
      <IdentityPanel />
      <div className={styles.card}>
        <h1 id="bot-login-title">
          {t(
            social.bindToken ? "botCloud.wechatBindTitle" : "botWebLogin.title",
          )}
        </h1>
        <p className={styles.description}>
          {t(
            social.bindToken
              ? "botCloud.wechatBindBody"
              : mode === "browser"
              ? "botWebLogin.enterpriseIntro"
              : mode !== "lynxce"
              ? "botOnboarding.loginUnavailable"
              : cloud
              ? "botWebLogin.intro"
              : legacy
              ? "botOnboarding.loginLegacyBody"
              : "botOnboarding.loginLynxceBody",
          )}
        </p>
        {error && <Alert type="error" message={error} showIcon />}
        {mode === "browser" && <EnterpriseSignIn />}
        {social.notice && (
          <p role="status" className={styles.notice}>
            {social.notice}
          </p>
        )}
        {social.bindToken ? (
          <BotLoginBind
            token={social.bindToken}
            locale={locale}
            onDone={signedIn}
            onBack={social.cancelBind}
          />
        ) : (
          mode === "lynxce" && (
            <>
              {legacy && (
                <div className={styles.bind}>
                  <label htmlFor="bot-login-legacy">
                    {t("botOnboarding.legacyPassword")}
                  </label>
                  <Input.Password
                    id="bot-login-legacy"
                    autoComplete="current-password"
                    value={legacyPassword}
                    onChange={(e) => setLegacyPassword(e.target.value)}
                  />
                </div>
              )}
              <LynxceSignInForm
                idPrefix="bot-login"
                webLayout
                busy={busy || social.waiting}
                submitLabel={
                  <>
                    {t("botWebLogin.submit")}
                    <ArrowRight size={16} aria-hidden="true" />
                  </>
                }
                passwordHint={t("botOnboarding.lynxceHint")}
                sendCode={async (target) =>
                  (await authApi.lynxceSendCode(target, locale)).channel
                }
                onCode={(target, code, password) =>
                  lynxceSignIn(() =>
                    authApi.lynxceCodeLogin(
                      target,
                      code,
                      locale,
                      legacyPassword,
                      password,
                    ),
                  )
                }
                onPassword={(account, password) =>
                  lynxceSignIn(() =>
                    authApi.lynxceLogin(
                      account,
                      password,
                      locale,
                      legacyPassword,
                    ),
                  )
                }
                onError={(e) =>
                  setError(apiErrorMessage(e, t("octopBot.failed"), t))
                }
                onClearError={() => {
                  setError("");
                  social.clear();
                }}
              />
              {cloud && social.buttons}
              {social.waiting && (
                <div className={styles.notice} role="status">
                  {t("botWebLogin.waiting")}
                </div>
              )}
            </>
          )
        )}
      </div>
    </section>
  );
}

/** Left half of the sign-in card: Chief and what the team does. */
function IdentityPanel() {
  const { t } = useTranslation();
  return (
    <aside className={styles.identity}>
      <div className={styles.brand}>
        <img src={mascot} alt="" />
        <span>Octop Bot</span>
      </div>
      <div className={styles.story}>
        <LoginMascot className={styles.mascot} />
        <h2>{t("botStart.heroTitle")}</h2>
        <p>{t("botStart.heroSub")}</p>
        <ul>
          {(
            [
              [UsersRound, "featureChief"],
              [MonitorSmartphone, "featureDevices"],
              [Cloud, "featureComputer"],
            ] as const
          ).map(([Icon, key]) => (
            <li key={key}>
              <Icon size={15} aria-hidden="true" />
              {t("botStart." + key)}
            </li>
          ))}
        </ul>
      </div>
      <div className={styles.crewWrap}>
        <CrewTicker />
      </div>
    </aside>
  );
}

/**
 * Octop theme build: this server has Octop accounts only. Lynxce accounts and
 * cloud instances sign in on their own servers, so those choices open them.
 */
function ThemeLoginCard() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [address, setAddress] = useState("");
  const [error, setError] = useState("");
  const openCloud = () => {
    const url = cloudLoginUrl(address);
    if (!url) {
      setError(t("botTheme.cloudInvalid"));
      return;
    }
    window.location.assign(url);
  };
  return (
    <section className={styles.split} aria-labelledby="bot-login-title">
      <IdentityPanel />
      <div className={styles.card}>
        <h1 id="bot-login-title">{t("botWebLogin.title")}</h1>
        <p className={styles.description}>{t("botTheme.intro")}</p>
        <button
          type="button"
          className={styles.choice}
          onClick={() => window.location.assign(CLOUD_LOGIN)}
        >
          <img src={lynxceLogo} alt="" className={styles.choiceIcon} />
          <span>
            <strong>
              {t("botTheme.lynxce")}
              <em>{t("botStart.recommended")}</em>
            </strong>
            <small>{t("botTheme.lynxceHint")}</small>
          </span>
          <ExternalLink size={15} aria-hidden="true" />
        </button>
        <button
          type="button"
          className={styles.choice}
          onClick={() => navigate(THEME_LOCAL_LOGIN)}
        >
          <span className={styles.choiceIcon}>
            <Server size={18} aria-hidden="true" />
          </span>
          <span>
            <strong>{t("botTheme.local")}</strong>
            <small>{t("botTheme.localHint")}</small>
          </span>
          <ArrowRight size={15} aria-hidden="true" />
        </button>
        <form
          className={styles.choice}
          onSubmit={(event) => {
            event.preventDefault();
            openCloud();
          }}
        >
          <span className={styles.choiceIcon}>
            <Cloud size={18} aria-hidden="true" />
          </span>
          <span>
            <strong>{t("botTheme.cloud")}</strong>
            <small>{t("botTheme.cloudHint")}</small>
            <span className={styles.cloudRow}>
              <Input
                aria-label={t("botTheme.cloudAddress")}
                placeholder="https://bot.example.com"
                inputMode="url"
                autoComplete="url"
                value={address}
                status={error ? "error" : undefined}
                onChange={(event) => {
                  setAddress(event.target.value);
                  setError("");
                }}
              />
              <Button htmlType="submit" disabled={!address.trim()}>
                {t("botTheme.cloudOpen")}
              </Button>
            </span>
          </span>
        </form>
        {error && <Alert type="error" message={error} showIcon />}
      </div>
    </section>
  );
}

const ENTERPRISE_ERRORS = [
  "denied",
  "not_member",
  "disabled",
  "state",
  "invalid_token",
  "exchange",
] as const;

/**
 * A company instance: members authorize with their Lynxce account in the browser. The
 * desktop app catches this navigation and opens its own sign-in window instead.
 */
function EnterpriseSignIn() {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const failure = new URLSearchParams(window.location.search).get("oidc_error");
  const reason = ENTERPRISE_ERRORS.find((r) => r === failure) ?? "generic";
  return (
    <>
      {failure && (
        <Alert
          type="error"
          showIcon
          message={t("botWebLogin.enterpriseError." + reason)}
        />
      )}
      <Button
        type="primary"
        size="large"
        block
        loading={busy}
        icon={<Building2 size={16} aria-hidden="true" />}
        onClick={() => {
          setBusy(true);
          const params = new URLSearchParams({
            redirect: loginDestination(BOT_HOME),
          });
          window.location.assign("/api/enterprise/login?" + params.toString());
          // The desktop app keeps this page and opens a sign-in window instead.
          window.setTimeout(() => setBusy(false), 3000);
        }}
      >
        {t("botWebLogin.enterpriseSubmit")}
      </Button>
    </>
  );
}
