import {
  lazy,
  Suspense,
  useContext,
  useEffect,
  useMemo,
  type ReactNode,
} from "react";
import { Spin } from "antd";
import {
  parsePath,
  UNSAFE_NavigationContext,
  useLocation,
  useSearchParams,
  type Navigator,
} from "react-router-dom";
import { octopBotApi } from "../../api/modules/octopBot";
import { useAgent } from "../../context/AgentContext";
import {
  BOT_SETTINGS,
  botCapabilityLink,
  type BotCapabilitySection,
} from "../../utils/botClientRoute";

const ConnectorsPage = lazy(() => import("../Agent/Connectors"));
const SkillPackagesPage = lazy(() => import("../SkillPackages"));
const KnowledgeBasesPage = lazy(() => import("../KnowledgeBases"));
const AdminPluginsPage = lazy(() => import("../Admin/Plugins"));
const ACPPage = lazy(() => import("../Agent/ACP"));
const CronJobsPage = lazy(() => import("../Control/CronJobs"));
const AgentPanel = lazy(() => import("./BotCapabilityPanels"));

function page(section: BotCapabilitySection): ReactNode {
  switch (section) {
    case "connectors":
      return <ConnectorsPage />;
    case "skill-packages":
      return <SkillPackagesPage />;
    case "knowledge":
      return <KnowledgeBasesPage />;
    case "plugins":
      return <AdminPluginsPage />;
    case "acp":
      return <ACPPage />;
    case "tasks":
      return <CronJobsPage />;
    default:
      return <AgentPanel section={section} />;
  }
}

/**
 * Upstream pages navigate to dashboard paths (``/chat``, ``/skill-packages``,
 * ``/admin/models``…). Inside the Bot client those land on the Bot equivalent,
 * and ``/chat`` on the Bot the area is scoped to.
 */
function BotLinks({ children }: { children: ReactNode }) {
  const context = useContext(UNSAFE_NavigationContext);
  const { pathname: here } = useLocation();
  const { activeAgentId } = useAgent();
  const value = useMemo(() => {
    const { basename, navigator } = context;
    const prefix = basename === "/" ? "" : basename;
    const mapped =
      (go: Navigator["push"]): Navigator["push"] =>
      (to, state, opts) => {
        const path = typeof to === "string" ? parsePath(to) : to;
        const full = path.pathname ?? "";
        const local =
          prefix && full.startsWith(prefix)
            ? full.slice(prefix.length) || "/"
            : full;
        const target = botCapabilityLink(local, activeAgentId);
        if (target === local) return go(to, state, opts);
        const [targetPath, targetQuery] = target.split("?", 2);
        go(
          {
            ...path,
            pathname: prefix + targetPath,
            search: targetQuery
              ? "?" + targetQuery
              : target.startsWith(BOT_SETTINGS)
              ? path.search
              : "",
          },
          target.startsWith(BOT_SETTINGS)
            ? { ...(state as object), from: here }
            : state,
          opts,
        );
      };
    const wrapped: Navigator = Object.assign(Object.create(navigator), {
      push: mapped(navigator.push.bind(navigator)),
      replace: mapped(navigator.replace.bind(navigator)),
    });
    return { ...context, navigator: wrapped };
  }, [context, activeAgentId, here]);
  return (
    <UNSAFE_NavigationContext.Provider value={value}>
      {children}
    </UNSAFE_NavigationContext.Provider>
  );
}

/** Point the agent pickers at the Bot the user came from, else the Chief. */
export function useInitialBot(from: string | undefined) {
  const [params] = useSearchParams();
  const { setActiveAgent } = useAgent();
  const visited = /^\/octop-bot\/bots\/([^/]+)/.exec(from ?? "")?.[1];
  const requested =
    params.get("bot") ?? (visited ? decodeURIComponent(visited) : null);
  useEffect(() => {
    if (requested) {
      setActiveAgent(requested);
      return;
    }
    let live = true;
    octopBotApi.workspace().then(
      (workspace) => {
        if (live && workspace.chief_id) setActiveAgent(workspace.chief_id);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
    // Once per visit: switching sections keeps the user's own pick.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}

/**
 * A former capability page, embedded in the settings centre. Its own links to
 * dashboard paths land on their Bot client equivalents.
 */
export function CapabilityPage({ section }: { section: BotCapabilitySection }) {
  return (
    <Suspense
      fallback={<Spin style={{ margin: "48px auto", display: "block" }} />}
    >
      <BotLinks>{page(section)}</BotLinks>
    </Suspense>
  );
}
