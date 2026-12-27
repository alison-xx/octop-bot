import { useState, type ReactNode } from "react";
import { Button, Dropdown, Input, Modal, type MenuProps } from "antd";
import {
  ArrowLeftRight,
  ArrowRight,
  Building2,
  Cloud,
  CalendarClock,
  Compass,
  Cpu,
  ExternalLink,
  Gauge,
  IdCard,
  LockKeyhole,
  LogOut,
  PanelsTopLeft,
  Settings2,
  Unplug,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  useLocation,
  useNavigate,
  type NavigateFunction,
} from "react-router-dom";
import { authApi } from "../../api/modules/auth";
import { preferencesApi } from "../../api/modules/preferences";
import { message } from "@/utils/antdMessage";
import { clearAuthToken } from "../../api/request";
import { holdDesktopLocalAutoLogin } from "../../api/desktopSession";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { applyGuestLocale, applyUserLocale } from "../../utils/locale";
import { isBotOnlyDesktop, isOctopTheme } from "../../utils/desktopBridge";
import { switchSurface } from "../../utils/surfaceMode";
import {
  BOT_CAPABILITY_UPSTREAM,
  BOT_HOME,
  BOT_SETTINGS,
  botSettingsPath,
  cloudLoginUrl,
} from "../../utils/botClientRoute";
import { CLOUD_LOGIN } from "../../api/modules/botWebLogin";
import { activateDefaultTheme } from "../../api/modules/themeWorkspace";
import { modal } from "../../utils/antdModal";
import { canAccessPath } from "../../utils/permissions";
import { LynxceAccountAvatar } from "../../components/LynxceAccountAvatar";
import { useLynxceAccount } from "../../context/LynxceAccountContext";
import { ONBOARDING_CHANGED } from "./onboarding/useOnboarding";
import { botOnboardingApi } from "../../api/modules/botOnboarding";
import { botCloudApi } from "../../api/modules/botCloud";
import lynxceLogo from "../../assets/providers/lynxce.png";
import { BotCharacter, octopCharacter } from "./BotCharacter";
import styles from "./accountMenu.module.less";
import { CreditsAmount, useRecharge } from "./CreditsWidgets";
import { OCTOP_BOT_SITE, openAccountWebsite } from "./botWebsite";
import { useBotServerInfo } from "./useBotServerInfo";
import { useEnterpriseDiscovery } from "./useEnterpriseDiscovery";
import { useEnterpriseQuota } from "./useEnterpriseQuota";
import { apiErrorMessage } from "../../utils/apiError";
import {
  formatCredits,
  resetCredits,
  useLynxceCredits,
} from "./useLynxceCredits";

/** Opening the cloud sign-in screen must not invalidate the paired local owner. */
export function openLynxceSignIn(
  username: string | undefined,
  navigate: NavigateFunction,
) {
  if (!isBotOnlyDesktop() || username !== "local")
    return signOutBotClient(username, navigate);
  holdDesktopLocalAutoLogin();
  navigate("/login", { replace: true });
}

export async function signOutBotClient(
  username: string | undefined,
  navigate: NavigateFunction,
) {
  if (username === "local") holdDesktopLocalAutoLogin();
  resetCredits();
  await authApi.logout();
  clearAuthToken();
  await applyGuestLocale();
  navigate("/login", { replace: true });
}

/** A person's name for the Bot client: never an internal id such as ``sso_1a2b…``. */
export function botAccountName(
  user:
    | { display_name?: string | null; username?: string | null }
    | null
    | undefined,
  fallback: string,
): string {
  const named = user?.display_name?.trim();
  if (named) return named;
  const username = user?.username?.trim() ?? "";
  return /^sso_[0-9a-f]+$/i.test(username) ? fallback : username;
}

export const LANGUAGES = [
  ["zh", "简体中文"],
  ["en", "English"],
] as const;

/** The signed-in user's interface language, saved as their preference. */
export function useLanguage() {
  const { i18n, t } = useTranslation();
  const current = i18n?.language?.startsWith("zh") ? "zh" : "en";
  const change = async (lang: string) => {
    try {
      const prefs = await preferencesApi.setLocale(lang);
      await applyUserLocale(prefs.locale);
    } catch {
      message.error(
        t("language.saveFailed", "Failed to save language preference"),
      );
    }
  };
  return [current, change] as const;
}

/** Sidebar footer: who is signed in, with settings and account actions. */
export default function AccountMenu({
  compact = false,
}: {
  compact?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const user = useCurrentUser();
  const navigate = useNavigate();
  const location = useLocation();
  // Signed in to Lynxce: that account's name, with the Lynxce mark. Otherwise
  // the local account ("local"), never a team or other borrowed name.
  const account = useLynxceAccount();
  const lynxceAccount = account?.account_id;
  const lynxceName = account?.display_name || lynxceAccount;
  const desktop = isBotOnlyDesktop();
  // A theme on a stock Octop server: a local account, with Lynxce and cloud one step away.
  const theme = isOctopTheme();
  const serverInfo = useBotServerInfo();
  // A private enterprise deployment has no Lynxce: people sign in to company accounts here.
  const company =
    !desktop && serverInfo?.capabilities?.enterprise_license === true;
  const lynxce = theme ? false : desktop ? Boolean(lynxceName) : !company;
  const [open, setOpen] = useState(false);
  const [cloud, setCloud] = useState<string | null>(null);
  const openCloud = () => {
    const url = cloudLoginUrl(cloud ?? "");
    if (!url) {
      message.error(t("botTheme.cloudInvalid"));
      return;
    }
    window.location.assign(url);
  };
  const useDefault = () =>
    modal.confirm({
      title: t("botTheme.defaultTitle"),
      content: t("botTheme.defaultBody"),
      okText: t("botTheme.defaultOk"),
      onOk: async () => {
        try {
          await activateDefaultTheme();
        } catch (error) {
          message.error(apiErrorMessage(error, t("octopBot.failed"), t));
          return;
        }
        window.location.assign("/");
      },
    });
  const name =
    lynxceName ||
    (desktop || theme
      ? user?.username || ""
      : botAccountName(user, t("botClient.account.lynxceUser")));
  const source = t(
    company
      ? "botClient.account.enterprise"
      : lynxce
      ? "botClient.account.lynxce"
      : "botClient.account.local",
  );
  const from = { state: { from: location.pathname } };
  const credits = useLynxceCredits();
  const enterprise = useEnterpriseDiscovery();
  // A hosted company instance: Lynxce enforces each member's monthly quota.
  const quota = useEnterpriseQuota(
    serverInfo?.enterprise === true && !company,
    open,
  );
  const modelRecharge = useRecharge();
  const openWebsite = async (scope: "account" | "recharge") => {
    setOpen(false);
    if (scope === "recharge" && credits.wallet?.source === "model") {
      await modelRecharge.recharge();
      return;
    }
    const id = lynxceAccount || credits.wallet?.account_id;
    if (!id) {
      if (
        scope === "account" &&
        !desktop &&
        (serverInfo?.edition === "web" || serverInfo?.edition === "server")
      ) {
        window.open(
          OCTOP_BOT_SITE + "/account.html",
          "_blank",
          "noopener,noreferrer",
        );
        return;
      }
      message.error(t("apiErrors.BOT_CLOUD_ACCOUNT_REQUIRED"));
      return;
    }
    try {
      await openAccountWebsite(scope, id);
    } catch (error) {
      message.error(apiErrorMessage(error, t("octopBot.failed"), t));
    }
  };
  const isMac = /Mac|iPhone|iPad/.test(navigator.userAgent);
  const go = (path: string) => navigate(path, from);
  const reopenGuide = async () => {
    try {
      await botOnboardingApi.change({ action: "restart" });
    } catch (error) {
      message.error(apiErrorMessage(error, t("octopBot.failed"), t));
      return;
    }
    window.dispatchEvent(new Event(ONBOARDING_CHANGED));
    // The guide opens over Chief's chat.
    navigate(BOT_HOME);
  };
  const plain = (
    key: string,
    icon: ReactNode,
    label: string,
    path: string,
    extra?: ReactNode,
  ) => ({ key, icon, label, extra, onClick: () => go(path) });
  // Straight to the places people open most; everything else is in Settings.
  const items: MenuProps["items"] = [
    // A stock Octop server keeps no usage series for the theme to chart.
    ...(theme
      ? []
      : [
          plain(
            "usage",
            <Gauge size={16} />,
            t("botSettings.sections.usage"),
            botSettingsPath("usage"),
          ),
        ]),
    plain(
      "models",
      <Cpu size={16} />,
      t("botSettings.sections.models"),
      botSettingsPath("models"),
    ),
    ...(canAccessPath(user, BOT_CAPABILITY_UPSTREAM.connectors)
      ? [
          plain(
            "connectors",
            <Unplug size={16} />,
            t("botSettings.tabs.connectors"),
            botSettingsPath("connect", "connectors"),
          ),
        ]
      : []),
    ...(canAccessPath(user, BOT_CAPABILITY_UPSTREAM.tasks)
      ? [
          plain(
            "tasks",
            <CalendarClock size={16} />,
            t("botSettings.tabs.tasks"),
            botSettingsPath("team", "tasks"),
          ),
        ]
      : []),
    // Cloud accounts without an active enterprise plan are invited to open one.
    ...(enterprise?.offer
      ? [
          plain(
            "enterprise",
            <Building2 size={16} />,
            t("botSettings.enterprise.menu"),
            botSettingsPath("enterprise"),
          ),
        ]
      : []),
    plain(
      "settings",
      <Settings2 size={16} />,
      t("botClient.menu.settings"),
      BOT_SETTINGS,
      <kbd className={styles.shortcut}>{isMac ? "⌘," : "Ctrl+,"}</kbd>,
    ),
    {
      key: "guide",
      icon: <Compass size={16} />,
      label: t("botGuide.title"),
      onClick: () => void reopenGuide(),
    },
    { type: "divider" as const },
    // The theme's "classic" is Octop's own dashboard, which only an admin can bring back.
    ...(theme
      ? [
          {
            key: "cloud",
            icon: <Cloud size={16} />,
            label: t("botTheme.menuCloud"),
            onClick: () => setCloud(""),
          },
          ...(user?.role === "admin"
            ? [
                {
                  key: "default",
                  icon: <PanelsTopLeft size={16} />,
                  label: t("botTheme.menuDefault"),
                  onClick: useDefault,
                },
              ]
            : []),
        ]
      : [
          {
            key: "classic",
            icon: <ArrowLeftRight size={16} />,
            label: t("surfaceMode.classic"),
            onClick: () => switchSurface("classic", "/chat"),
          },
        ]),
    // Desktop without Lynxce has neither an account centre nor a sign-out.
    ...(lynxce || !desktop ? [{ type: "divider" as const }] : []),
    // Orders, plans and invoices live on the website, opened in the system browser.
    ...(lynxce
      ? [
          {
            key: "account",
            icon: <IdCard size={16} />,
            label: t("botClient.menu.accountCenter"),
            extra: <ExternalLink size={13} aria-hidden="true" />,
            onClick: () => void openWebsite("account"),
          },
        ]
      : []),
    // Desktop without Lynxce signs in from the card above; there is nothing to sign out of.
    ...(desktop && !lynxce
      ? []
      : [
          {
            key: "logout",
            danger: true,
            icon: <LogOut size={16} />,
            label: t(desktop ? "botClient.menu.lynxceSignOut" : "auth.logout"),
            onClick: async () => {
              if (desktop && lynxceAccount) {
                try {
                  await botCloudApi.logout(lynxceAccount);
                  window.dispatchEvent(new Event("octop-bot-account-changed"));
                } catch {
                  message.error(t("octopBot.failed"));
                  return;
                }
              }
              await openLynxceSignIn(user?.username, navigate);
            },
          },
        ]),
  ];
  // Company accounts show the person like a Lynxce account, without Lynxce's mark or wallet.
  const signedIn = lynxce || company;
  const avatar = signedIn ? (
    <LynxceAccountAvatar
      key={lynxceAccount}
      name={name}
      url={account ? account.avatar_url : user?.avatar_url}
    />
  ) : (
    <span className={styles.avatar} data-chief>
      <BotCharacter
        look={{ ...octopCharacter, source: "character" }}
        size={26}
        badges={false}
      />
    </span>
  );
  const badge = lynxce && (
    <img className={styles.badge} src={lynxceLogo} alt="" />
  );
  // Top of the menu: who is signed in and what the account can spend.
  const card = signedIn ? (
    <div className={styles.card}>
      <div className={styles.cardWho}>
        <span className={styles.avatarWrap} data-size="large">
          {avatar}
          {badge}
        </span>
        <span className={styles.who}>
          <strong className={styles.name}>{name}</strong>
          <small>{source}</small>
        </span>
      </div>
      {credits.wallet && (
        <div className={styles.balance}>
          <strong>
            {formatCredits(credits.wallet.credits, i18n.language)}
            <small>{t("botClient.menu.credits")}</small>
          </strong>
        </div>
      )}
      {quota?.limited && (
        <div className={styles.quota}>
          {t("botSettings.enterprise.myQuota", {
            used: formatCredits(quota.used_credits ?? 0, i18n.language),
            limit: formatCredits(quota.monthly_credits ?? 0, i18n.language),
          })}
        </div>
      )}
      {credits.wallet && (
        <div className={styles.cardActions}>
          <Button type="primary" onClick={() => void openWebsite("recharge")}>
            {t("botCredits.recharge")}
          </Button>
          <Button
            onClick={() => {
              setOpen(false);
              navigate(botSettingsPath("usage"), {
                state: { from: location.pathname },
              });
            }}
          >
            {t("botClient.menu.usage")}
          </Button>
        </div>
      )}
    </div>
  ) : (
    <div className={styles.card} data-local>
      <div className={styles.cardWho}>
        <span className={styles.avatarWrap} data-size="large">
          {avatar}
        </span>
        <span className={styles.who}>
          <strong className={styles.name}>{name}</strong>
          <small>
            <LockKeyhole size={11} aria-hidden="true" />
            {source}
          </small>
        </span>
      </div>
      <p>{t(theme ? "botTheme.groupsHint" : "botClient.menu.localHint")}</p>
      <Button
        type="primary"
        onClick={() => {
          setOpen(false);
          if (theme) window.location.assign(CLOUD_LOGIN);
          else void openLynxceSignIn(user?.username, navigate);
        }}
      >
        {t("botClient.menu.lynxceSignIn")}
        <ArrowRight size={15} aria-hidden="true" />
      </Button>
    </div>
  );
  return (
    <>
      <Dropdown
        trigger={["click"]}
        placement="topLeft"
        open={open}
        onOpenChange={setOpen}
        menu={{
          items,
          className: styles.menu,
          onClick: () => setOpen(false),
        }}
        popupRender={(menu) => (
          <div className={styles.panel}>
            {card}
            {menu}
          </div>
        )}
        overlayClassName={styles.overlay}
      >
        <button
          type="button"
          className={styles.trigger}
          data-compact={compact || undefined}
          aria-label={name + " · " + t("botClient.menu.settings")}
          title={compact ? name + " · " + source : undefined}
        >
          <span className={styles.avatarWrap}>
            {avatar}
            {badge}
          </span>
          {!compact && (
            <span className={styles.who}>
              <span className={styles.name}>{name}</span>
              <small>
                {credits.wallet ? <CreditsAmount credits={credits} /> : source}
              </small>
            </span>
          )}
        </button>
      </Dropdown>
      {theme && (
        <Modal
          open={cloud !== null}
          title={t("botTheme.menuCloud")}
          okText={t("botTheme.cloudOpen")}
          onOk={openCloud}
          onCancel={() => setCloud(null)}
          destroyOnHidden
        >
          <p>{t("botTheme.cloudHint")}</p>
          <Input
            autoFocus
            value={cloud ?? ""}
            placeholder="https://bot.example.com"
            aria-label={t("botTheme.cloudAddress")}
            onChange={(event) => setCloud(event.target.value)}
            onPressEnter={openCloud}
          />
        </Modal>
      )}
    </>
  );
}
