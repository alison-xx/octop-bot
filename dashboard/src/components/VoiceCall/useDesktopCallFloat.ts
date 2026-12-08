import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  voiceAvatarUrl,
  type VoiceCallVoice,
} from "../../api/modules/voiceCall";
import { getDesktopBridge } from "../../utils/desktopBridge";
import type { VoiceCallEngine } from "./callEngine";

export interface CallFloatInput {
  voice?: VoiceCallVoice;
  name: string;
  state: string;
  status: string;
  muted: boolean;
  canMute: boolean;
  startedAt: number | null;
}

const portraits = new Map<string, Promise<string | null>>();

/** The shell's window loads nothing from the network, so the portrait travels inline. */
function portraitDataUrl(src: string): Promise<string | null> {
  let pending = portraits.get(src);
  if (!pending) {
    pending = fetch(src)
      .then((response) => (response.ok ? response.blob() : null))
      .then(
        (blob) =>
          blob &&
          new Promise<string | null>((resolve) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result));
            reader.onerror = () => resolve(null);
            reader.readAsDataURL(blob);
          }),
      )
      .catch(() => null);
    portraits.set(src, pending);
  }
  return pending;
}

/**
 * Keep the desktop shell's floating call window in step with the call, and
 * run its mute / hang-up buttons. A no-op in browsers and on older shells.
 */
export function useDesktopCallFloat(
  input: CallFloatInput | null,
  engine: VoiceCallEngine | null,
) {
  const { t } = useTranslation();
  // Read once: a contextBridge object need not keep its identity between reads.
  const [bridge] = useState(() => getDesktopBridge()?.callFloat ?? null);
  const src = voiceAvatarUrl(input?.voice?.avatar);
  const [avatar, setAvatar] = useState<string | null>(null);
  useEffect(() => {
    if (!bridge || !src) return;
    let live = true;
    void portraitDataUrl(new URL(src, window.location.href).href).then(
      (value) => live && setAvatar(value),
    );
    return () => {
      live = false;
    };
  }, [bridge, src]);

  const payload = input
    ? JSON.stringify({
        name: input.name,
        avatar,
        state: input.state,
        status: input.status,
        muted: input.muted,
        canMute: input.canMute,
        startedAt: input.startedAt,
        working: false,
        dark: document.documentElement.dataset.theme === "dark",
        labels: {
          mute: t("voiceCall.mute"),
          unmute: t("voiceCall.unmute"),
          hangup: t("voiceCall.hangup"),
          restore: t("voiceCall.pip.restore"),
          working: t("voiceCall.pip.working"),
        },
      })
    : null;
  const sent = useRef<string | null>(null);
  useEffect(() => {
    if (!bridge || payload === sent.current) return;
    sent.current = payload;
    bridge.update(payload ? JSON.parse(payload) : null);
  }, [bridge, payload]);
  useEffect(
    () => () => {
      if (sent.current) bridge?.update(null);
      sent.current = null;
    },
    [bridge],
  );

  useEffect(() => {
    if (!bridge || !engine) return;
    return bridge.onCommand((command) => {
      if (command === "hangup") engine.hangup();
      else if (command === "mute") engine.setMuted(!engine.getSnapshot().muted);
    });
  }, [bridge, engine]);
}
