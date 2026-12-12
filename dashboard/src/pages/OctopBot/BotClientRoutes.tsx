import {
  lazy,
  Suspense,
  useEffect,
  useMemo,
  useRef,
  type ReactNode,
} from "react";
import {
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigate,
  useParams,
} from "react-router-dom";
import { ConfigProvider, theme as antdTheme, type ThemeConfig } from "antd";
import BrandLoading from "../../components/BrandLoading";
import { useTheme } from "../../context/ThemeContext";
import {
  BOT_HOME,
  BOT_CLOUD,
  BOT_GUIDE,
  BOT_MARKET,
  BOT_SETTINGS,
  LOCAL_ADMIN_PATHS,
  botClientDestination,
  botSettingsPath,
} from "../../utils/botClientRoute";
import {
  getDesktopBridge,
  isBotWebClient,
  isOctopTheme,
} from "../../utils/desktopBridge";
import { useBotServerInfo } from "./useBotServerInfo";
import styles from "./index.module.less";
import {
  applyBotLook,
  loadBotLook,
  lookTokens,
  useBotLook,
} from "./settings/appearance";
import "./settings/appearance.module.less";

const Workspace = lazy(() => import("./index"));
const CloudWorkspace = lazy(() => import("./CloudWorkspace"));
const Settings = lazy(() => import("./BotClientSettings"));
const Setup = lazy(() => import("./BotClientSetup"));
const Guide = lazy(() => import("./BotGettingStarted"));
const Market = lazy(() => import("./BotMarket"));

// Neutral black-and-white accents for the Bot client, also inside portals.
// antd derives selection fills, focus borders and outlines from colorPrimary;
// from near-black or near-white that gives heavy dark blocks, so the soft
// grey derivatives are set explicitly.
function neutralTheme(isDark: boolean): ThemeConfig {
  const c = isDark
    ? {
        primary: "#ededed",
        selected: "rgba(255,255,255,0.10)",
        selectedHover: "rgba(255,255,255,0.14)",
        hover: "rgba(255,255,255,0.06)",
        border: "rgba(255,255,255,0.32)",
        outline: "rgba(255,255,255,0.08)",
      }
    : {
        primary: "#191919",
        selected: "#f0f0f0",
        selectedHover: "#ebebeb",
        hover: "#f5f5f5",
        border: "#bfbfbf",
        outline: "rgba(0,0,0,0.06)",
      };
  return {
    token: {
      colorPrimary: c.primary,
      colorLink: c.primary,
      ...(isDark ? { colorTextLightSolid: "#161616" } : {}),
      controlItemBgActive: c.selected,
      controlItemBgActiveHover: c.selectedHover,
      controlItemBgHover: c.hover,
      colorPrimaryBg: c.selected,
      colorPrimaryBgHover: c.selectedHover,
      colorPrimaryBorder: c.border,
      colorPrimaryBorderHover: c.border,
      controlOutline: c.outline,
    },
    components: {
      Select: {
        optionSelectedBg: c.selected,
        optionSelectedFontWeight: 500,
        optionActiveBg: c.hover,
        activeBorderColor: c.border,
        hoverBorderColor: c.border,
        activeOutlineColor: c.outline,
      },
      Input: {
        activeBorderColor: c.border,
        hoverBorderColor: c.border,
        activeShadow: `0 0 0 3px ${c.outline}`,
      },
      InputNumber: {
        activeBorderColor: c.border,
        hoverBorderColor: c.border,
        activeShadow: `0 0 0 3px ${c.outline}`,
      },
      DatePicker: {
        activeBorderColor: c.border,
        hoverBorderColor: c.border,
        activeShadow: `0 0 0 3px ${c.outline}`,
      },
      Menu: {
        itemSelectedBg: c.selected,
        itemSelectedColor: isDark ? "#ededed" : "#191919",
        itemActiveBg: c.selectedHover,
        itemHoverBg: c.hover,
      },
    },
  };
}
/**
 * The app shell pins Button, Switch and Tabs to black/off-white with component
 * tokens, which win over a nested ``token.colorPrimary``. Re-derive them from the
 * Bot client's primary (neutral, or the accent chosen in Appearance).
 */
function accentComponents(
  token: NonNullable<ThemeConfig["token"]>,
  isDark: boolean,
): NonNullable<ThemeConfig["components"]> {
  const d = antdTheme.getDesignToken({
    algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
    token: { colorPrimary: token.colorPrimary },
  });
  const primary = d.colorPrimary;
  const ink = token.colorTextLightSolid ?? d.colorTextLightSolid;
  return {
    Button: {
      colorPrimary: primary,
      colorPrimaryHover: d.colorPrimaryHover,
      colorPrimaryActive: d.colorPrimaryActive,
      primaryColor: ink,
      primaryShadow: "none",
    },
    Switch: {
      colorPrimary: primary,
      colorPrimaryHover: d.colorPrimaryHover,
      handleBg: "#ffffff",
    },
    Tabs: {
      itemColor: d.colorText,
      itemSelectedColor: primary,
      itemHoverColor: d.colorPrimaryHover,
      itemActiveColor: d.colorPrimaryActive,
      inkBarColor: primary,
    },
  };
}

/**
 * Neutral accents, the html marker the Bot client styles key off, and the
 * account's chosen look. ``sync`` loads that look once signed in.
 */
function BotClientTheme({
  children,
  sync = false,
}: {
  children: ReactNode;
  sync?: boolean;
}) {
  const { isDark } = useTheme();
  const look = useBotLook();
  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-bot-client", "");
    return () => root.removeAttribute("data-bot-client");
  }, []);
  useEffect(() => applyBotLook(look), [look]);
  useEffect(() => {
    if (sync) loadBotLook().catch(() => undefined);
  }, [sync]);
  const theme = useMemo(() => {
    const base = neutralTheme(isDark);
    const token = { ...base.token, ...lookTokens(look, isDark) };
    return {
      ...base,
      token,
      components: { ...base.components, ...accentComponents(token, isDark) },
    };
  }, [isDark, look]);
  // Dropdowns grow to fit their options instead of clipping to the field width.
  return (
    <ConfigProvider theme={theme} popupMatchSelectWidth={false}>
      {children}
    </ConfigProvider>
  );
}

export function BotClientSetupRoute() {
  return (
    <BotClientTheme>
      <Suspense fallback={<BrandLoading viewport />}>
        <Setup />
      </Suspense>
    </BotClientTheme>
  );
}

/** Legacy chat links and upstream dashboard paths land on their Bot page. */
/** Octop theme: a group is an Octop team, which chats at its own Bot address. */
function TeamRedirect() {
  const { groupId = "" } = useParams();
  const location = useLocation();
  return (
    <Navigate
      replace
      to={BOT_HOME + "/bots/" + encodeURIComponent(groupId)}
      state={location.state}
    />
  );
}

function BotRedirect() {
  const location = useLocation();
  const mapped = botClientDestination(location.pathname);
  // A Bot path without a route here (e.g. cloud on the web build) goes home.
  const to = mapped === location.pathname ? BOT_HOME : mapped;
  return (
    <Navigate
      replace
      to={to.startsWith(BOT_SETTINGS) ? to + location.search : to}
      state={location.state}
    />
  );
}

export default function BotClientRoutes() {
  const navigate = useNavigate();
  const location = useLocation();
  const web = isBotWebClient();
  const serverInfo = useBotServerInfo(web);
  // Private enterprise deployments are web builds administered here (see BotClientSettings).
  const localAdmin =
    !web || serverInfo?.capabilities?.enterprise_license === true;
  // Until the server answers, an admin page opened directly waits instead of going home.
  // A stock Octop server (theme build) never answers: its admin pages go home at once.
  const adminPending = web && !isOctopTheme() && serverInfo === null;
  // IPC callbacks subscribe once and read the route through this ref.
  const current = useRef({ navigate, path: location.pathname });
  useEffect(() => {
    current.current = { navigate, path: location.pathname };
  }, [navigate, location.pathname]);
  useEffect(
    () =>
      getDesktopBridge()?.onBotShortcut?.((action) => {
        const { navigate, path } = current.current;
        if (action === "cloud") {
          if (path !== BOT_CLOUD)
            navigate(BOT_CLOUD, { state: { from: path } });
          return;
        }
        const inDirectory = /^\/octop-bot\/(bots|groups)\//.test(path);
        navigate(inDirectory ? path : BOT_HOME, {
          state: { botShortcut: action },
          replace: inDirectory,
        });
      }),
    [],
  );
  useEffect(
    () =>
      getDesktopBridge()?.onOpenBotSettings?.(() => {
        const { navigate, path } = current.current;
        if (!path.startsWith(BOT_SETTINGS))
          navigate(BOT_SETTINGS, { state: { from: path } });
      }),
    [],
  );
  // ⌘, (Ctrl+,) opens the settings centre from anywhere in the client.
  useEffect(() => {
    const keydown = (event: KeyboardEvent) => {
      if (event.isComposing || event.repeat || event.altKey) return;
      if (!(event.metaKey || event.ctrlKey) || event.key !== ",") return;
      const { navigate, path } = current.current;
      event.preventDefault();
      if (!path.startsWith(BOT_SETTINGS))
        navigate(BOT_SETTINGS, { state: { from: path } });
    };
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, []);
  return (
    <BotClientTheme sync>
      <div className={styles.client} data-bot-client>
        <Suspense fallback={<BrandLoading viewport />}>
          <Routes>
            <Route path={BOT_HOME} element={<Workspace />} />
            {!isBotWebClient() && (
              <>
                <Route path={BOT_CLOUD} element={<CloudWorkspace />} />
                <Route path={BOT_GUIDE} element={<Guide />} />
              </>
            )}
            <Route
              path="/octop-bot/bots/:agentId/:threadId?"
              element={<Workspace />}
            />
            {/* A stock Octop server (theme build) has no friends or market; its groups are teams. */}
            <Route
              path="/octop-bot/groups/:groupId"
              element={isOctopTheme() ? <TeamRedirect /> : <Workspace />}
            />
            {!isOctopTheme() && (
              <>
                <Route
                  path="/octop-bot/friends/:friendView?/:friendId?"
                  element={<Workspace />}
                />
                <Route
                  path={BOT_MARKET + "/:slug?/:action?"}
                  element={<Market />}
                />
              </>
            )}
            <Route
              path={BOT_SETTINGS + "/:section?/:tab?"}
              element={<Settings />}
            />
            {(localAdmin || adminPending) &&
              LOCAL_ADMIN_PATHS.map((path) => (
                <Route
                  key={path}
                  path={path}
                  element={
                    localAdmin ? <Settings /> : <BrandLoading viewport />
                  }
                />
              ))}
            <Route
              path="/admin/models"
              element={<Navigate replace to={botSettingsPath("models")} />}
            />
            <Route
              path="/chat/:agentId?/:threadId?"
              element={<BotRedirect />}
            />
            <Route path="*" element={<BotRedirect />} />
          </Routes>
        </Suspense>
      </div>
    </BotClientTheme>
  );
}
