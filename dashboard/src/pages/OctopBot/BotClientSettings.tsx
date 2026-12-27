import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Select, Spin } from "antd";
import {
  ArrowLeft,
  ArrowLeftRight,
  Check,
  FolderLock,
  LogOut,
  X,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router-dom";
import { useIsMobile } from "../../hooks/useIsMobile";
import { lynxceBotApi } from "../../api/modules/lynxceBot";
import { refreshBotModels, useLynxceStatus } from "../../hooks/useLynxceStatus";
import LynxceAccount from "./LynxceAccount";
import BotNotifySettings from "./BotNotifySettings";
import OctopImport from "./OctopImport";
import RetainedFolders from "./RetainedFolders";
import { providerApi } from "../../api/modules/provider";
import type { ResolvedModel } from "../../api/types";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import {
  getDesktopBridge,
  isBotWebClient,
  isOctopTheme,
} from "../../utils/desktopBridge";
import { CLOUD_LOGIN } from "../../api/modules/botWebLogin";
import { switchSurface } from "../../utils/surfaceMode";
import { buildNavSections } from "../../layouts/sidebarNav";
import { routeConfigs } from "../../routes";
import { userCan } from "../../utils/permissions";
import {
  BOT_HOME,
  BOT_GUIDE,
  BOT_SETTINGS,
  LOCAL_ADMIN_PATHS,
  botClientDestination,
  botSettingsPath,
  parseBotSettingsPath,
  type BotSettingsSection,
} from "../../utils/botClientRoute";
import { useInitialBot } from "./BotCapabilities";
import SettingsNav from "./settings/SettingsNav";
import SettingsOverview from "./settings/SettingsOverview";
import SettingsPalette from "./settings/SettingsPalette";
import SettingsTabs from "./settings/SettingsTabs";
import SettingsUsage from "./settings/SettingsUsage";
import SettingsAppearance from "./settings/SettingsAppearance";
import SettingsVoiceCall from "./settings/SettingsVoiceCall";
import SettingsEnterprise from "./settings/SettingsEnterprise";
import {
  enterpriseSectionMode,
  isTabbedSection,
  legacySection,
  visibleSections,
  visibleTabs,
  type SettingsScope,
  type SettingsTab,
} from "./settings/settingsModel";
import center from "./settings/SettingsCenter.module.less";
import { ownModelKeysApi } from "../../api/modules/ownModelKeys";
import { apiErrorMessage } from "../../utils/apiError";
import ModelsPage from "../Settings/Models";
import { useProviders } from "../Settings/Models/useProviders";
import { LocalServiceCard } from "../Settings/Models/components";
import { findConfiguredProvider } from "../Settings/Models/presetUtils";
import {
  botAccountName,
  LANGUAGES,
  openLynxceSignIn,
  signOutBotClient,
  useLanguage,
} from "./AccountMenu";
import { LYNXCE_ACCOUNT_SITE, useRecharge } from "./CreditsWidgets";
import BotAboutPanel from "./BotAboutPanel";
import { formatCredits, useLynxceCredits } from "./useLynxceCredits";
import { useBotServerInfo } from "./useBotServerInfo";
import { LynxceAccountAvatar } from "../../components/LynxceAccountAvatar";
import { useLynxceAccount } from "../../context/LynxceAccountContext";
import styles from "./index.module.less";
import settings from "./BotClientSettings.module.less";
import ModelName from "./ModelName";
import OwnKeysSection from "./OwnKeysSection";
import type { OwnKeyList } from "../../api/modules/ownModelKeys";
import sourcesUi from "./modelSources.module.less";
import menuStyles from "./accountMenu.module.less";
import lynxceLogo from "../../assets/providers/lynxce.png";
import { BotCharacter, octopCharacter } from "./BotCharacter";

/** This computer's Ollama, through the existing service card (install, start, models). */
function LocalModels({ onSaved }: { onSaved: () => void }) {
  const { t } = useTranslation();
  const { presets, providers, fetchAll, error, loading } = useProviders();
  const refresh = async () => {
    await fetchAll();
    onSaved();
  };
  const ollama = presets.find((p) => p.id === "ollama");
  if (loading) return <Spin />;
  if (error)
    return (
      <Alert
        type="error"
        message={error}
        action={
          <Button onClick={() => void fetchAll()}>{t("octopBot.retry")}</Button>
        }
      />
    );
  return ollama ? (
    <LocalServiceCard
      preset={ollama}
      provider={findConfiguredProvider(ollama, providers) ?? null}
      onSaved={refresh}
      isHover={false}
      onMouseEnter={() => {}}
      onMouseLeave={() => {}}
    />
  ) : (
    <p className={sourcesUi.note}>{t("botClient.localUnavailable")}</p>
  );
}

/** A dialog or drawer on screen; closed ones can linger hidden in the DOM. */
function layerOpen(): boolean {
  return Array.from(
    document.querySelectorAll('[aria-modal="true"], .octop-drawer-open'),
  ).some((el) => el.getClientRects().length > 0);
}

export default function BotClientSettings() {
  const { t, i18n } = useTranslation();
  const user = useCurrentUser();
  const navigate = useNavigate();
  const location = useLocation();
  const from = botClientDestination(location.state?.from ?? BOT_HOME);
  const back = from.startsWith(BOT_SETTINGS) ? BOT_HOME : from;
  const prefillInput = location.state?.prefillInput;
  const cloud = userCan(user, "providers");
  const local = userCan(user, "ollama_models");
  const [models, setModels] = useState<ResolvedModel[] | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [foldersOpen, setFoldersOpen] = useState(false);
  const web = isBotWebClient();
  const account = useLynxceStatus(!web);
  const credits = useLynxceCredits();
  const serverInfo = useBotServerInfo();
  const edition = serverInfo?.edition;
  const cloudEdition = edition === "cloud";
  const cloudAccount = useLynxceAccount();
  const displayName =
    cloudAccount?.display_name ||
    cloudAccount?.account_id ||
    botAccountName(user, t("botClient.account.lynxceUser"));
  const { recharge, opening } = useRecharge();
  // A private enterprise deployment is a web build without Lynxce sign-in: its admin runs users,
  // directory sign-in and security from here, and every account is a company account.
  const privateEnterprise =
    serverInfo?.capabilities?.enterprise_license === true;
  // A theme on a stock Octop server signs in with that server's own accounts.
  const theme = isOctopTheme();
  const lynxceSignedIn =
    (web && !privateEnterprise && !theme) || Boolean(cloudAccount);
  // Private deployments have no credits: the account section is just the account.
  const accountCopy = privateEnterprise ? "enterprise" : undefined;
  const adminItems =
    (!lynxceSignedIn && (edition === "desktop" || edition === "server")) ||
    privateEnterprise
      ? buildNavSections(user)
          .find((group) => group.id === "admin")
          ?.items.filter((item) => LOCAL_ADMIN_PATHS.includes(item.path)) ?? []
      : [];
  const activeAdmin = adminItems.find(
    (item) => item.path === location.pathname,
  );
  const adminRoute =
    activeAdmin &&
    routeConfigs.find((route) => route.path === activeAdmin.path);
  const [ownKeys, setOwnKeys] = useState<OwnKeyList | null>(null);
  const [localOpen, setLocalOpen] = useState(false);
  const [switchError, setSwitchError] = useState("");
  const [switching, setSwitching] = useState(false);
  const refreshSource = () => {
    refreshBotModels();
    refresh();
  };
  const activateOtherSource = async () => {
    if (switching) return;
    setSwitching(true);
    try {
      if ((await providerApi.listResolvedModels()).length > 0)
        await lynxceBotApi.clearModel();
      setSwitchError("");
      refreshSource();
    } catch (e) {
      setSwitchError(apiErrorMessage(e, t("octopBot.failed"), t));
    } finally {
      setSwitching(false);
    }
  };
  // Cloud: stop chatting on my own key; the key stays in "My API keys".
  const switchToLynxce = async () => {
    if (switching) return;
    setSwitching(true);
    try {
      await ownModelKeysApi.leave();
      setSwitchError("");
      refreshSource();
    } catch (e) {
      setSwitchError(apiErrorMessage(e, t("octopBot.failed"), t));
    } finally {
      setSwitching(false);
    }
  };
  const [full, setFull] = useState(false);
  const [language, setLanguage] = useLanguage();
  const isMobile = useIsMobile();
  useInitialBot(location.state?.from);
  const scope: SettingsScope = {
    user,
    cloudTenant: cloudEdition && user?.role !== "admin",
    enterpriseOffer: Boolean(serverInfo?.capabilities?.enterprise_offer),
    enterprise: serverInfo?.enterprise === true,
  };
  const sections = visibleSections(scope);
  const tabsBySection: Partial<Record<BotSettingsSection, SettingsTab[]>> = {};
  for (const name of sections)
    if (isTabbedSection(name)) tabsBySection[name] = visibleTabs(name, scope);
  const parsed = parseBotSettingsPath(location.pathname);
  const requested =
    parsed?.section ?? legacySection(location.state?.tab) ?? null;
  const section: BotSettingsSection | null = activeAdmin
    ? null
    : requested && (requested === "about" || sections.includes(requested))
    ? requested
    : isMobile
    ? null
    : "overview";
  const sectionTabs = section ? tabsBySection[section] ?? [] : [];
  const tab: SettingsTab | undefined = sectionTabs.length
    ? sectionTabs.find((value) => value === parsed?.tab) ?? sectionTabs[0]
    : undefined;
  const [paletteOpen, setPaletteOpen] = useState(false);
  // Moving around the centre keeps where "close" returns to and any draft.
  const open = useCallback(
    (next: BotSettingsSection | null, nextTab?: string) =>
      navigate(next ? botSettingsPath(next, nextTab) : BOT_SETTINGS, {
        state: { ...location.state, tab: undefined },
      }),
    [navigate, location.state],
  );
  const openPath = useCallback(
    (path: string) => navigate(path, { state: { from: location.pathname } }),
    [navigate, location.pathname],
  );
  const refresh = () => setRevision((value) => value + 1);
  useEffect(() => {
    let active = true;
    setError("");
    providerApi.listResolvedModels().then(
      (items) => {
        if (active) setModels(items);
      },
      (err) => {
        if (active)
          setError(apiErrorMessage(err, t("models.loadProvidersFailed"), t));
      },
    );
    return () => {
      active = false;
    };
  }, [revision, t]);
  const personalModel =
    account.status?.connected && account.status.selected_model;
  const ownModel = ownKeys?.in_use ? ownKeys.selected_model : null;
  // A model chosen on the account (Lynxce or one of my keys) wins over this
  // computer's configured services until "use local models" clears it.
  const accountModel = ownModel || personalModel || null;
  // Cloud lists no host services; the account's own choice is the model.
  const currentModel =
    accountModel ||
    (cloudEdition
      ? ownKeys?.selected_model ?? null
      : models?.[0]?.model ?? null);
  const ready = cloudEdition || Boolean(accountModel || models?.length);
  const returnToChat = () =>
    navigate(back, {
      replace: true,
      state:
        back === BOT_GUIDE
          ? { step: "team", returnTo: location.state?.guideReturnTo }
          : prefillInput
          ? { prefillInput }
          : null,
    });
  useEffect(() => {
    const keydown = (event: KeyboardEvent) => {
      if (event.isComposing || event.repeat) return;
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((value) => !value);
        return;
      }
      // Esc closes the innermost layer first: a dialog, a drawer, then the centre.
      if (event.key === "Escape" && !paletteOpen && !layerOpen()) {
        event.preventDefault();
        returnToChat();
      }
    };
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  });
  const attention: Partial<Record<BotSettingsSection, boolean>> = {
    models: models !== null && !ready,
  };
  const nav = (
    <SettingsNav
      sections={sections}
      current={section}
      attention={attention}
      onOpen={(next) => open(next)}
      onSearch={() => setPaletteOpen(true)}
      admin={
        adminItems.length > 0 && (
          <>
            <h2 className={center.navHeading}>{t("botSettings.localAdmin")}</h2>
            {adminItems.map((item) => (
              <button
                key={item.key}
                type="button"
                aria-current={
                  activeAdmin?.key === item.key ? "page" : undefined
                }
                onClick={() => navigate(item.path, { state: location.state })}
              >
                {item.icon}
                <span className={center.navLabel}>{t(item.labelKey)}</span>
              </button>
            ))}
          </>
        )
      }
    />
  );
  const showNav = !isMobile || (!section && !activeAdmin);
  return (
    <section className={center.root}>
      <div className={`${center.dragBand} octop-desktop-drag`} />
      <div className={center.panel}>
        {showNav && isMobile && (
          <div className={center.mobileBar}>
            <Button
              type="text"
              icon={<ArrowLeft size={17} />}
              onClick={returnToChat}
            >
              {t(back === BOT_GUIDE ? "botGuide.resume" : "common.backToChat")}
            </Button>
          </div>
        )}
        {showNav && nav}
        {!showNav || !isMobile ? (
          <main className={center.main}>
            {isMobile ? (
              <div className={center.mobileBar}>
                <Button
                  type="text"
                  icon={<ArrowLeft size={17} />}
                  onClick={() => open(null)}
                >
                  {t("botClient.menu.settings")}
                </Button>
              </div>
            ) : (
              <Button
                className={center.close}
                shape="circle"
                icon={<X size={16} />}
                aria-label={t(
                  back === BOT_GUIDE ? "botGuide.resume" : "botSettings.close",
                )}
                title={t(
                  back === BOT_GUIDE ? "botGuide.resume" : "botSettings.close",
                )}
                onClick={returnToChat}
              />
            )}
            <div
              className={center.content}
              key={adminRoute ? "admin" : section ?? "none"}
            >
              {adminRoute ? (
                adminRoute.element
              ) : !section ? null : section === "overview" ? (
                <SettingsOverview
                  sections={sections}
                  tabs={tabsBySection}
                  ready={ready}
                  currentModel={currentModel}
                  onOpen={open}
                />
              ) : isTabbedSection(section) && tab ? (
                <SettingsTabs
                  section={section}
                  tabs={sectionTabs}
                  current={tab}
                  onTab={(next) => open(section, next)}
                />
              ) : section === "appearance" ? (
                <SettingsAppearance />
              ) : section === "usage" ? (
                <SettingsUsage />
              ) : section === "voice" ? (
                <SettingsVoiceCall />
              ) : section === "enterprise" ? (
                <SettingsEnterprise
                  mode={enterpriseSectionMode(scope) ?? "offer"}
                  license={privateEnterprise}
                />
              ) : section === "general" ? (
                <div className={settings.page}>
                  <h2>{t("botSettings.sections.general")}</h2>
                  <p className={settings.description}>
                    {t("botSettings.general.description")}
                  </p>
                  <div className={settings.group}>
                    <div className={settings.row}>
                      <span>
                        {t("botClient.nav.language")}
                        <small>
                          {t("botClient.settingsDescriptions.languageHint")}
                        </small>
                      </span>
                      <Select
                        className={settings.select}
                        value={language}
                        onChange={(lang) => void setLanguage(lang)}
                        options={LANGUAGES.map(([value, label]) => ({
                          value,
                          label,
                        }))}
                      />
                    </div>
                    <div className={settings.row}>
                      <span>
                        {t("surfaceMode.label")}
                        <small>{t("surfaceMode.hint")}</small>
                      </span>
                      <Button
                        icon={<ArrowLeftRight size={15} />}
                        onClick={() => switchSurface("classic", "/chat")}
                      >
                        {t("surfaceMode.classic")}
                      </Button>
                    </div>
                  </div>
                  <h3 className={center.subhead}>
                    {t("botNotify.settingsTitle")}
                  </h3>
                  <p className={settings.description}>
                    {t("botClient.settingsDescriptions.notifications")}
                  </p>
                  <BotNotifySettings />
                  <h3 className={center.subhead}>
                    {t("botClient.nav.desktopAndPrivacy")}
                  </h3>
                  <p className={settings.description}>
                    {t("botClient.settingsDescriptions.privacy")}
                  </p>
                  <div className={settings.group}>
                    {getDesktopBridge()?.showBotOrb && (
                      <div className={settings.row}>
                        <span>
                          {t("botClient.nav.floatingButton")}
                          <small>{t("botClient.nav.floatingButtonHint")}</small>
                        </span>
                        <Button
                          onClick={() => getDesktopBridge()?.showBotOrb?.()}
                        >
                          {t("botClient.showOrb")}
                        </Button>
                      </div>
                    )}
                    <div className={settings.row}>
                      <span>
                        {t("octopBot.retainedFolders")}
                        <small>{t("botClient.nav.retainedFoldersHint")}</small>
                      </span>
                      <Button
                        icon={<FolderLock size={15} />}
                        onClick={() => setFoldersOpen(true)}
                      >
                        {t("botClient.nav.manage")}
                      </Button>
                    </div>
                  </div>
                  {edition === "desktop" && <OctopImport />}
                </div>
              ) : section === "about" ? (
                <BotAboutPanel />
              ) : section === "account" ? (
                <div className={`${settings.page} ${settings.wide}`}>
                  <h2>
                    {t("botClient.nav.account", { context: accountCopy })}
                  </h2>
                  <p className={settings.description}>
                    {t("botClient.settingsDescriptions.account", {
                      context: accountCopy,
                    })}
                  </p>
                  <div
                    className={`${menuStyles.card} ${settings.accountCard}`}
                    data-local={
                      !(lynxceSignedIn || cloudEdition || privateEnterprise) ||
                      undefined
                    }
                  >
                    <div className={menuStyles.cardWho}>
                      <span className={menuStyles.avatarWrap} data-size="large">
                        {lynxceSignedIn || cloudEdition || privateEnterprise ? (
                          <LynxceAccountAvatar
                            key={cloudAccount?.account_id}
                            name={displayName}
                            url={
                              cloudAccount
                                ? cloudAccount.avatar_url
                                : user?.avatar_url
                            }
                          />
                        ) : (
                          <span className={menuStyles.avatar} data-chief>
                            <BotCharacter
                              look={{ ...octopCharacter, source: "character" }}
                              size={26}
                              badges={false}
                            />
                          </span>
                        )}
                        {(lynxceSignedIn || cloudEdition) && (
                          <img
                            className={menuStyles.badge}
                            src={lynxceLogo}
                            alt=""
                          />
                        )}
                      </span>
                      <span className={menuStyles.who}>
                        <strong className={menuStyles.name}>
                          {displayName}
                        </strong>
                        <small>
                          {t(
                            privateEnterprise
                              ? "botClient.account.enterprise"
                              : lynxceSignedIn || cloudEdition
                              ? "botClient.account.lynxce"
                              : "botClient.account.local",
                          )}
                        </small>
                      </span>
                    </div>
                    {lynxceSignedIn || cloudEdition ? (
                      <>
                        {credits.wallet && (
                          <div className={menuStyles.balance}>
                            <strong>
                              {formatCredits(
                                credits.wallet.credits,
                                i18n?.language,
                              )}
                              <small>{t("botClient.menu.credits")}</small>
                            </strong>
                          </div>
                        )}
                        <div className={menuStyles.cardActions}>
                          <Button
                            type="primary"
                            disabled={!credits.wallet}
                            loading={opening}
                            onClick={() => void recharge()}
                          >
                            {t("botCredits.recharge")}
                          </Button>
                          <Button onClick={() => open("usage")}>
                            {t("botClient.menu.usage")}
                          </Button>
                        </div>
                      </>
                    ) : privateEnterprise ? null : (
                      <>
                        <p>
                          {t(
                            theme
                              ? "botTheme.groupsHint"
                              : "botClient.menu.localHint",
                          )}
                        </p>
                        <Button
                          type="primary"
                          onClick={() =>
                            theme
                              ? window.location.assign(CLOUD_LOGIN)
                              : void openLynxceSignIn(user?.username, navigate)
                          }
                        >
                          {t("botClient.menu.lynxceSignIn")}
                        </Button>
                      </>
                    )}
                  </div>
                  <div className={settings.group}>
                    <div className={settings.row}>
                      <span>{t("botClient.account.sessionRow")}</span>
                      <span className={settings.rowActions}>
                        {(lynxceSignedIn || cloudEdition) && (
                          <a
                            href={LYNXCE_ACCOUNT_SITE}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            {t("botClient.account.centre")}
                          </a>
                        )}
                        <Button
                          icon={<LogOut size={15} />}
                          onClick={() =>
                            void signOutBotClient(user?.username, navigate)
                          }
                        >
                          {t("auth.logout")}
                        </Button>
                      </span>
                    </div>
                  </div>
                  {!web && credits.status === "none" && (
                    <section
                      className={settings.promo}
                      aria-labelledby="bot-lynxce-promo"
                    >
                      <div>
                        <h3 id="bot-lynxce-promo">
                          {t("botClient.account.promoTitle")}
                        </h3>
                        <ul>
                          {(
                            [
                              "promoComputer",
                              "promoModels",
                              "promoDevices",
                            ] as const
                          ).map((key) => (
                            <li key={key}>
                              <Check size={16} aria-hidden="true" />
                              {t(`botClient.account.${key}`)}
                            </li>
                          ))}
                        </ul>
                        <small>{t("botClient.account.promoMove")}</small>
                      </div>
                      <div>
                        <Button
                          type="primary"
                          size="large"
                          block
                          onClick={() =>
                            void openLynxceSignIn(user?.username, navigate)
                          }
                        >
                          {t("botClient.account.signIn")}
                        </Button>
                        <small>{t("botClient.account.promoRegister")}</small>
                      </div>
                    </section>
                  )}
                </div>
              ) : web && !cloudEdition && (cloud || local) ? (
                <div className={settings.page}>
                  <h2>{t("botClient.nav.models")}</h2>
                  <p className={settings.description}>
                    {t("botClient.settingsDescriptions.models")}
                  </p>
                  <ModelsPage chatOnly onConnectionSaved={refreshBotModels} />
                </div>
              ) : full ? (
                <>
                  <div className={styles.catalogBack}>
                    <Button
                      type="text"
                      icon={<ArrowLeft size={15} />}
                      onClick={() => {
                        setFull(false);
                        refresh();
                      }}
                    >
                      {t("botClient.settings")}
                    </Button>
                  </div>
                  {switchError && (
                    <Alert
                      type="error"
                      message={switchError}
                      action={
                        <Button onClick={() => void activateOtherSource()}>
                          {t("octopBot.retry")}
                        </Button>
                      }
                    />
                  )}
                  <ModelsPage
                    chatOnly
                    onConnectionSaved={activateOtherSource}
                  />
                </>
              ) : (
                <div className={styles.connectScroll}>
                  <div className={sourcesUi.page} data-bot-connect>
                    <header className={sourcesUi.head}>
                      <div>
                        <h1>{t("botClient.nav.models")}</h1>
                        {ready ? (
                          <p>{t("botModels.body")}</p>
                        ) : (
                          <>
                            <p>{t("botClient.settingsDescriptions.models")}</p>
                            <h2>{t("botModels.setupTitle")}</h2>
                            <p>{t("botModels.setupBody")}</p>
                          </>
                        )}
                      </div>
                      {currentModel && (
                        <p className={sourcesUi.current} aria-live="polite">
                          <span>{t("botModels.current")}</span>
                          <ModelName id={currentModel} />
                        </p>
                      )}
                    </header>
                    {error && (
                      <Alert
                        type="error"
                        showIcon
                        message={error}
                        action={
                          <Button onClick={refresh}>
                            {t("octopBot.retry")}
                          </Button>
                        }
                      />
                    )}
                    {models && !ready && !error && !cloudEdition && (
                      <p className={sourcesUi.note}>
                        {t(
                          web
                            ? "modelConfig.promptMessageNoPermission"
                            : "botClient.connectHint",
                        )}
                      </p>
                    )}
                    {(cloudEdition || !web) && (
                      <section
                        className={sourcesUi.section}
                        aria-labelledby="lynxce-models-title"
                      >
                        <div className={sourcesUi.sectionHead}>
                          <h2 id="lynxce-models-title">
                            {t("botModels.lynxce.title")}
                            <span className={sourcesUi.tag}>
                              {t("botModels.lynxce.billing")}
                            </span>
                          </h2>
                        </div>
                        <div className={sourcesUi.card}>
                          {cloudEdition ? (
                            <>
                              <p className={sourcesUi.note}>
                                {t("botClient.account.cloudModels")}
                              </p>
                              {ownKeys?.in_use && (
                                <Button
                                  loading={switching}
                                  onClick={() => void switchToLynxce()}
                                >
                                  {t("botModels.lynxce.use")}
                                </Button>
                              )}
                              {switchError && (
                                <Alert
                                  type="error"
                                  showIcon
                                  message={switchError}
                                />
                              )}
                            </>
                          ) : (
                            <LynxceAccount
                              key={user?.username}
                              owner={user?.username ?? ""}
                              status={account.status}
                              statusError={account.error}
                              onReload={account.reload}
                              onSaved={refreshSource}
                            />
                          )}
                        </div>
                      </section>
                    )}
                    <OwnKeysSection
                      cloud={cloudEdition}
                      revision={revision}
                      onState={setOwnKeys}
                      onChanged={refreshSource}
                    />
                    {!web && (local || cloud || Boolean(models?.length)) && (
                      <section
                        className={sourcesUi.section}
                        aria-labelledby="local-models-title"
                      >
                        <div className={sourcesUi.sectionHead}>
                          <h2 id="local-models-title">
                            {t("botModels.local.title")}
                            <span className={sourcesUi.tag}>
                              {t("botModels.local.billing")}
                            </span>
                          </h2>
                          {cloud && (
                            <Button type="link" onClick={() => setFull(true)}>
                              {t("botClient.manage")}
                            </Button>
                          )}
                        </div>
                        {local &&
                          (localOpen ? (
                            <LocalModels
                              onSaved={() => void activateOtherSource()}
                            />
                          ) : (
                            <button
                              type="button"
                              className={sourcesUi.emptyRow}
                              onClick={() => setLocalOpen(true)}
                            >
                              <strong>{t("botModels.local.ollama")}</strong>
                              <span>{t("botModels.local.ollamaHint")}</span>
                            </button>
                          ))}
                        {Boolean(models?.length) && (
                          <div className={sourcesUi.card}>
                            <ul
                              className={settings.models}
                              tabIndex={
                                (models?.length ?? 0) > 3 ? 0 : undefined
                              }
                              aria-label={t("botClient.availableModels")}
                            >
                              {models?.map((m) => (
                                <li
                                  key={JSON.stringify([m.provider_id, m.model])}
                                >
                                  <ModelName id={m.model} name={m.name} />
                                </li>
                              ))}
                            </ul>
                            {accountModel ? (
                              <Button
                                loading={switching}
                                onClick={() => void activateOtherSource()}
                              >
                                {t("botModels.local.use")}
                              </Button>
                            ) : (
                              <span className={sourcesUi.inUse}>
                                <span
                                  aria-hidden="true"
                                  className={sourcesUi.dot}
                                />
                                {t("botModels.local.inUse")}
                              </span>
                            )}
                          </div>
                        )}
                        {switchError && (
                          <Alert
                            type="error"
                            message={switchError}
                            action={
                              <Button
                                onClick={() => void activateOtherSource()}
                              >
                                {t("octopBot.retry")}
                              </Button>
                            }
                          />
                        )}
                      </section>
                    )}
                    <footer className={sourcesUi.footer}>
                      {prefillInput && (
                        <p className={sourcesUi.note}>
                          {t("botClient.draftKept")}
                        </p>
                      )}
                      <Button
                        type="primary"
                        size="large"
                        disabled={!ready}
                        onClick={returnToChat}
                      >
                        {t(
                          back === BOT_GUIDE
                            ? "botGuide.resume"
                            : location.state?.from
                            ? "common.backToChat"
                            : "botClient.startChat",
                        )}
                      </Button>
                    </footer>
                  </div>
                </div>
              )}
            </div>
          </main>
        ) : null}
      </div>
      <SettingsPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        sections={sections}
        tabs={tabsBySection}
        desktop={edition === "desktop"}
        onOpen={({ section: next, tab: nextTab }) => open(next, nextTab)}
        onNavigate={openPath}
      />
      {foldersOpen && <RetainedFolders onClose={() => setFoldersOpen(false)} />}
    </section>
  );
}
