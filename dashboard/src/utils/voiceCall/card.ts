/**
 * After a call the thread gets a "📞" line carrying the call's metadata and
 * the call's sentences as ordinary messages. Clients that draw a call card
 * show the card and hide those sentences.
 */

export interface VoiceCallCardLine {
  role: "user" | "bot";
  text: string;
}

export interface VoiceCallCardData {
  callId: string;
  seconds: number;
  mode: string;
  voice: string | null;
  lines: VoiceCallCardLine[];
}

interface WithKwargs {
  metadata?: { additional_kwargs?: Record<string, unknown> } | null;
}

function kwargs(message: WithKwargs): Record<string, unknown> | null {
  const value = message.metadata?.additional_kwargs;
  return value && typeof value === "object" && !Array.isArray(value)
    ? value
    : null;
}

/** Read ``additional_kwargs.octop_voice_call``; null when absent or malformed. */
export function parseVoiceCallCard(
  message: WithKwargs,
): VoiceCallCardData | null {
  const raw = kwargs(message)?.octop_voice_call;
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const data = raw as Record<string, unknown>;
  const callId = typeof data.call_id === "string" ? data.call_id.trim() : "";
  if (!callId) return null;
  const seconds =
    typeof data.seconds === "number" && Number.isFinite(data.seconds)
      ? Math.max(0, data.seconds)
      : 0;
  const lines: VoiceCallCardLine[] = Array.isArray(data.lines)
    ? data.lines.flatMap((line) => {
        if (!line || typeof line !== "object") return [];
        const { role, text } = line as { role?: unknown; text?: unknown };
        if (typeof text !== "string" || !text.trim()) return [];
        return [{ role: role === "user" ? "user" : "bot", text: text.trim() }];
      })
    : [];
  return {
    callId,
    seconds,
    mode: typeof data.mode === "string" ? data.mode : "",
    voice: typeof data.voice === "string" ? data.voice : null,
    lines,
  };
}

/** ``additional_kwargs.octop_voice_call_turn``: the call a sentence belongs to. */
export function voiceCallTurnId(message: WithKwargs): string | null {
  const value = kwargs(message)?.octop_voice_call_turn;
  return typeof value === "string" && value ? value : null;
}

/** Drop a call's sentences when that call's card is in the list. */
export function hideVoiceCallTurns<T extends WithKwargs>(messages: T[]): T[] {
  const drawn = new Set<string>();
  for (const message of messages) {
    const card = parseVoiceCallCard(message);
    if (card) drawn.add(card.callId);
  }
  if (drawn.size === 0) return messages;
  return messages.filter((message) => {
    if (parseVoiceCallCard(message)) return true;
    const turn = voiceCallTurnId(message);
    return !turn || !drawn.has(turn);
  });
}

/**
 * Copy the call fields from a history entry into ``additional_kwargs``. The
 * history endpoint may carry them on the entry itself or nested under
 * ``additional_kwargs``; both shapes land in the same place.
 */
export function voiceCallKwargsFromEntry(
  entry: Record<string, unknown>,
): Record<string, unknown> | null {
  const nested =
    entry.additional_kwargs &&
    typeof entry.additional_kwargs === "object" &&
    !Array.isArray(entry.additional_kwargs)
      ? (entry.additional_kwargs as Record<string, unknown>)
      : {};
  const out: Record<string, unknown> = {};
  for (const key of ["octop_voice_call", "octop_voice_call_turn"]) {
    const value = entry[key] ?? nested[key];
    if (value != null) out[key] = value;
  }
  return Object.keys(out).length > 0 ? out : null;
}
