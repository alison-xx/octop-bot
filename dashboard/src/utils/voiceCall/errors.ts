/**
 * Voice-call error codes → what the client says and offers. The server's
 * ``message`` is localized and preferred; these keys are the fallback and the
 * pre-dial reasons (``unavailable_code``).
 */

export type CallErrorAction = "topup" | "settings" | "retry" | null;

const KNOWN_CODES = [
  "LYNXCE_ACCOUNT_REQUIRED",
  "INSUFFICIENT_CREDITS",
  "VOICE_CALL_UNAVAILABLE",
  "VOICE_CALL_BUSY",
  "AGENT_NOT_FOUND",
  "AGENT_NOT_RUNNING",
  "NETWORK_ERROR",
  "VOICE_CALL_KEY_REQUIRED",
  "VOICE_CALL_KEY_INVALID",
  "VOICE_CALL_KEY_NO_BALANCE",
  "AUTH_FAILED",
] as const;

export type CallErrorCode = (typeof KNOWN_CODES)[number];

/** The three codes that are about the user's own 千问 key. */
export function isOwnKeyError(code: string | null | undefined): boolean {
  return (
    code === "VOICE_CALL_KEY_REQUIRED" ||
    code === "VOICE_CALL_KEY_INVALID" ||
    code === "VOICE_CALL_KEY_NO_BALANCE"
  );
}

/** i18n key under ``voiceCall.errors``; unknown codes read as unavailable. */
export function callErrorKey(code: string | null | undefined): string {
  const known = (KNOWN_CODES as readonly string[]).includes(code ?? "");
  return `voiceCall.errors.${known ? code : "VOICE_CALL_UNAVAILABLE"}`;
}

/** The one button a failed call offers. */
export function callErrorAction(
  code: string | null | undefined,
): CallErrorAction {
  if (code === "INSUFFICIENT_CREDITS") return "topup";
  if (isOwnKeyError(code)) return "settings";
  if (
    code === "NETWORK_ERROR" ||
    code === "VOICE_CALL_BUSY" ||
    code === "VOICE_CALL_UNAVAILABLE" ||
    code === "AGENT_NOT_RUNNING"
  )
    return "retry";
  return null;
}

export type MicProblem =
  | "insecure"
  | "unsupported"
  | "denied"
  | "no_device"
  | "busy"
  | "unknown";

/** Why the microphone cannot be used before even asking for it. */
export function micPrecheck(env: {
  isSecureContext: boolean;
  hasMediaDevices: boolean;
  hasAudioWorklet: boolean;
}): MicProblem | null {
  if (!env.isSecureContext) return "insecure";
  if (!env.hasMediaDevices || !env.hasAudioWorklet) return "unsupported";
  return null;
}

/** ``getUserMedia`` rejection → what to tell the user. */
export function micErrorKind(error: unknown): MicProblem {
  const name =
    error && typeof error === "object" && "name" in error
      ? String((error as { name: unknown }).name)
      : "";
  switch (name) {
    case "NotAllowedError":
    case "PermissionDeniedError":
    case "SecurityError":
      return "denied";
    case "NotFoundError":
    case "DevicesNotFoundError":
    case "OverconstrainedError":
      return "no_device";
    case "NotReadableError":
    case "TrackStartError":
    case "AbortError":
      return "busy";
    default:
      return "unknown";
  }
}

/** Socket close codes that must not be retried (protocol §V). */
export function closeIsFinal(code: number): boolean {
  return code === 4001 || code === 4003 || code === 4404 || code === 1000;
}
