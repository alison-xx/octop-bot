import { getApiUrl, getWsUrl } from "../config";
import { getAuthToken, request, requestBlob } from "../request";
import { botServerOnly } from "./botServerOnly";

/** Realtime voice calls with a Bot (mobile/PROTOCOL.md §V). */

export type VoiceCallMode = "lynxce" | "own_key" | "none";

export interface VoiceCallVoice {
  id: string;
  name: string;
  style: string;
  gender: "female" | "male";
  language: "zh" | "en";
  /** Server-relative path of the voice's portrait (no auth). */
  avatar?: string | null;
}

export interface VoiceCallVoices {
  default: string;
  voices: VoiceCallVoice[];
}

export interface BotVoiceCallSettings {
  voice: string;
  voice_is_default: boolean;
  available: boolean;
  unavailable_code?: string | null;
  credits_per_minute?: number | null;
  mode: VoiceCallMode;
  credits_left?: number | null;
  greeting: boolean;
}

export interface VoiceCallPreferences {
  voice: string;
  greeting: boolean;
  mode: VoiceCallMode;
  own_key: { allowed: boolean; configured: boolean; key_hint?: string | null };
  key_help_url: string;
}

export interface OwnKeyTestResult {
  ok: boolean;
  code?: string | null;
  message?: string | null;
}

const json = (body: unknown): RequestInit => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const agentPath = (agentId: string) =>
  `/agents/${encodeURIComponent(agentId)}/voice-call`;

/** ``/api/voice-call/...`` from the server → a URL this page can load. */
export function voiceAvatarUrl(avatar: string | null | undefined): string {
  if (!avatar) return "";
  if (/^(https?:|data:|blob:)/.test(avatar)) return avatar;
  return getApiUrl(avatar.replace(/^\/api(?=\/)/, ""));
}

let voicesCache: Promise<VoiceCallVoices> | null = null;

export const voiceCallApi = {
  /** The voice catalog; cached for the page's lifetime (it changes only with releases). */
  voices(): Promise<VoiceCallVoices> {
    voicesCache ??= botServerOnly(() =>
      request<VoiceCallVoices>("/voice-call/voices"),
    ).catch((error) => {
      voicesCache = null;
      throw error;
    });
    return voicesCache;
  },
  /** A ~5 s sample of the voice (needs the Bearer token, so fetched as a blob). */
  preview(voiceId: string): Promise<Blob> {
    return requestBlob(
      `/voice-call/voices/${encodeURIComponent(voiceId)}/preview`,
    );
  },
  botSettings(agentId: string) {
    return botServerOnly(() =>
      request<BotVoiceCallSettings>(agentPath(agentId)),
    );
  },
  /** ``null`` follows the account default. */
  setBotVoice(agentId: string, voice: string | null) {
    return request<BotVoiceCallSettings>(agentPath(agentId), {
      method: "PUT",
      ...json({ voice }),
    });
  },
  preferences() {
    return request<VoiceCallPreferences>("/voice-call/preferences");
  },
  setPreferences(patch: { voice?: string; greeting?: boolean }) {
    return request<VoiceCallPreferences>("/voice-call/preferences", {
      method: "PUT",
      ...json(patch),
    });
  },
  saveOwnKey(apiKey: string) {
    return request<VoiceCallPreferences>("/voice-call/own-key", {
      method: "PUT",
      ...json({ api_key: apiKey }),
    });
  },
  removeOwnKey() {
    return request<VoiceCallPreferences>("/voice-call/own-key", {
      method: "DELETE",
    });
  },
  /** Without a key, tests the saved one. */
  testOwnKey(apiKey?: string) {
    return request<OwnKeyTestResult>("/voice-call/own-key/test", {
      method: "POST",
      ...json(apiKey ? { api_key: apiKey } : {}),
    });
  },
};

/** The call socket, authenticated like the chat socket (``?token=``). */
export function voiceCallSocketUrl(
  agentId: string,
  options: {
    threadId?: string | null;
    voice?: string | null;
    callId?: string | null;
    resume?: string | null;
  } = {},
): string {
  const params = new URLSearchParams();
  const token = getAuthToken();
  if (token) params.set("token", token);
  if (options.threadId) params.set("thread_id", options.threadId);
  if (options.voice) params.set("voice", options.voice);
  if (options.callId && options.resume) {
    params.set("call_id", options.callId);
    params.set("resume", options.resume);
  }
  return `${getWsUrl(`${agentPath(agentId)}/ws`)}?${params.toString()}`;
}
