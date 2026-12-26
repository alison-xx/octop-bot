import type { TFunction } from "i18next";

/** Rooms from before 1.1.1 stored the server's internal wording with a Bot id in it. */
const START_FAILURE = /agent '[^']+' (failed to start|not running)/;

/** A member's stored error, in words the owner can act on. */
export function memberErrorText(text: string, t: TFunction): string {
  const match = START_FAILURE.exec(text);
  if (!match) return text;
  return t(
    match[1] === "not running"
      ? "botGroupChat.memberNotRunning"
      : "botGroupChat.memberFailed",
  );
}
