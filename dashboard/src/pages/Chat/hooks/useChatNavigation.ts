import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { useLocation } from "react-router-dom";
import { useChatNavigate } from "../ChatRouteContext";
import { octopThreadsApi } from "../../../api/modules/octopThreads";
import { octopAgentsApi } from "../../../api/modules/octopAgents";
import * as chatStore from "./chatStore";
import {
  pickPreferredSession,
  isPendingThread,
  clearPendingThread,
  type Session,
  type ThreadProbeResult,
} from "./useSessions";
import { EMPTY_CHAT_SESSION_KEY } from "../constants";

interface UseChatNavigationParams {
  routeAgentId: string | undefined;
  threadId: string | undefined;
  resolvedAgentId: string | null | undefined;
  activeThreadId: string | null;
  sessions: Session[];
  sessionsLoading: boolean;
  prefillInputRef: React.MutableRefObject<string>;
  loadHistory: (threadId: string) => Promise<void>;
  clearMessages: () => void;
  ensureThreadInList: (
    threadId: string,
    stillCurrent?: () => boolean,
  ) => Promise<ThreadProbeResult>;
  fetchSessions: (activeId?: string) => Promise<Session[]>;
  refreshAgents: (opts?: { silent?: boolean }) => Promise<void>;
}

export function useChatNavigation({
  routeAgentId,
  threadId,
  resolvedAgentId,
  activeThreadId,
  sessions,
  sessionsLoading,
  prefillInputRef,
  loadHistory,
  clearMessages,
  ensureThreadInList,
  fetchSessions,
  refreshAgents,
}: UseChatNavigationParams) {
  const navigate = useChatNavigate();
  const location = useLocation();
  // One-shot blank-chat intent from minimal nav "+" on non-chat routes.
  const initialNavDone = useRef<string | null>(null);

  useLayoutEffect(() => {
    if (
      !resolvedAgentId ||
      !(location.state as { newChat?: boolean } | null)?.newChat
    )
      return;
    initialNavDone.current = resolvedAgentId;
    navigate(location.pathname, { replace: true, state: null });
  }, [location.state, navigate, location.pathname, resolvedAgentId]);

  useEffect(() => {
    if (!resolvedAgentId) return;
    if (activeThreadId) {
      if (isPendingThread(activeThreadId)) return;
      void loadHistory(activeThreadId);
    } else {
      const emptySnap = chatStore.getSnapshot(EMPTY_CHAT_SESSION_KEY);
      if (emptySnap.messages.length === 0 && !emptySnap.isStreaming) {
        clearMessages();
      }
    }
  }, [activeThreadId, resolvedAgentId, loadHistory, clearMessages]);

  const markedAgentReadRef = useRef<string | null>(null);
  const markAgentRead = useCallback(() => {
    if (!resolvedAgentId) return;
    void octopAgentsApi
      .markRead(resolvedAgentId)
      .then(() => refreshAgents({ silent: true }))
      .catch(() => {});
  }, [resolvedAgentId, refreshAgents]);

  useEffect(() => {
    if (!resolvedAgentId) return;
    if (markedAgentReadRef.current === resolvedAgentId) return;
    markedAgentReadRef.current = resolvedAgentId;
    markAgentRead();
  }, [resolvedAgentId, markAgentRead]);

  useEffect(() => {
    const refreshBadges = () => void refreshAgents({ silent: true });
    refreshBadges();
    const intervalId = window.setInterval(refreshBadges, 10_000);
    const onVisibility = () => {
      if (document.visibilityState === "visible") refreshBadges();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [refreshAgents]);

  useEffect(() => {
    return chatStore.onStreamEvent((event) => {
      if (
        event.kind === "streamEnd" &&
        !event.cancelled &&
        event.sessionId === (activeThreadId ?? "")
      ) {
        void fetchSessions(activeThreadId ?? undefined);
      }
    });
  }, [activeThreadId, fetchSessions]);

  // A proactive run (cron) created or wrote to a thread outside the chat socket:
  // refresh the list — and the open thread's history — without a page reload.
  useEffect(() => {
    return chatStore.onSessionEvent((event) => {
      if (event.kind !== "sessionsChanged") return;
      if (event.agentId && resolvedAgentId && event.agentId !== resolvedAgentId)
        return;
      void fetchSessions(activeThreadId ?? undefined);
      // A push (cron / proactive care) just bumped this agent's unread count
      // while the user is looking at it: clear it instead of leaving the badge
      // stuck until a switch away and back (#3342).
      if (document.visibilityState === "visible") markAgentRead();
      if (!activeThreadId || event.sessionId !== activeThreadId) return;
      chatStore.invalidateHistory(activeThreadId);
      void loadHistory(activeThreadId);
    });
  }, [
    activeThreadId,
    resolvedAgentId,
    fetchSessions,
    loadHistory,
    markAgentRead,
  ]);

  const chatUrlStateRef = useRef<{ agentId?: string; threadId?: string }>({});

  useEffect(() => {
    const prev = chatUrlStateRef.current;
    if (
      routeAgentId &&
      prev.agentId &&
      prev.agentId !== routeAgentId &&
      threadId &&
      threadId === prev.threadId
    ) {
      initialNavDone.current = null;
      navigate(`/chat/${routeAgentId}`, { replace: true });
      clearMessages();
    }
    chatUrlStateRef.current = { agentId: routeAgentId, threadId };
  }, [routeAgentId, threadId, navigate, clearMessages]);

  useEffect(() => {
    if (sessionsLoading || prefillInputRef.current) return;
    const agent = resolvedAgentId;
    if (!agent) return;
    if (threadId) {
      initialNavDone.current = agent;
      return;
    }
    if (initialNavDone.current === agent) return;
    initialNavDone.current = agent;
    if (sessions.length > 0) {
      const preferred = pickPreferredSession(sessions);
      if (preferred) {
        void octopThreadsApi.rebind(agent, preferred.id).catch(() => {});
        navigate(`/chat/${agent}/${preferred.id}`, { replace: true });
      }
    } else if (!routeAgentId) {
      navigate(`/chat/${agent}`, { replace: true });
    }
  }, [
    sessions,
    sessionsLoading,
    threadId,
    resolvedAgentId,
    routeAgentId,
    navigate,
    prefillInputRef,
  ]);

  const ensureThreadAttemptRef = useRef<symbol | null>(null);
  const [threadMetadataFailed, setThreadMetadataFailed] = useState(false);
  const retryThreadMetadata = useCallback(() => {
    ensureThreadAttemptRef.current = null;
    setThreadMetadataFailed(false);
  }, []);
  useEffect(() => {
    if (!threadMetadataFailed) return;
    window.addEventListener("online", retryThreadMetadata);
    return () => window.removeEventListener("online", retryThreadMetadata);
  }, [threadMetadataFailed, retryThreadMetadata]);
  useLayoutEffect(() => {
    setThreadMetadataFailed(false);
    return () => {
      ensureThreadAttemptRef.current = null;
    };
  }, [resolvedAgentId, threadId]);

  useEffect(() => {
    if (!resolvedAgentId || !threadId || sessionsLoading) return;
    if (isPendingThread(threadId)) {
      if (sessions.some((s) => s.id === threadId)) {
        clearPendingThread(threadId);
      }
      return;
    }
    if (sessions.some((s) => s.id === threadId)) {
      setThreadMetadataFailed(false);
      ensureThreadAttemptRef.current = null;
      return;
    }
    if (threadMetadataFailed) return;
    // Thread missing from the visible page (or list is empty after load).
    // Probe the API — only rewrite the URL when the probe confirms absence.
    // Do not treat a still-loading / failed list as "deleted".
    const attemptKey = Symbol(threadId);
    if (ensureThreadAttemptRef.current !== null) {
      return;
    }
    ensureThreadAttemptRef.current = attemptKey;
    void ensureThreadInList(
      threadId,
      () => ensureThreadAttemptRef.current === attemptKey,
    ).then((result) => {
      if (ensureThreadAttemptRef.current !== attemptKey) return;
      // Only rewrite when the probe confirms absence — keep URL on found/unknown.
      if (result === "unknown") setThreadMetadataFailed(true);
      if (result !== "missing") return;
      const preferred = pickPreferredSession(sessions);
      if (preferred) {
        void octopThreadsApi
          .rebind(resolvedAgentId, preferred.id)
          .catch(() => {});
        navigate(`/chat/${resolvedAgentId}/${preferred.id}`, { replace: true });
      } else {
        navigate(`/chat/${resolvedAgentId}`, { replace: true });
      }
    });
  }, [
    resolvedAgentId,
    threadId,
    sessions,
    sessionsLoading,
    navigate,
    ensureThreadInList,
    threadMetadataFailed,
  ]);

  const resetNavForAgentSwitch = () => {
    initialNavDone.current = null;
    ensureThreadAttemptRef.current = null;
  };

  const markInitialNavDone = (agentId: string) => {
    initialNavDone.current = agentId;
  };

  return {
    resetNavForAgentSwitch,
    markInitialNavDone,
    threadMetadataFailed,
    retryThreadMetadata,
  };
}
