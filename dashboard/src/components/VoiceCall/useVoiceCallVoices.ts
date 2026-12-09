import { useCallback, useEffect, useRef, useState } from "react";
import {
  voiceCallApi,
  type VoiceCallVoice,
  type VoiceCallVoices,
} from "../../api/modules/voiceCall";

/** The voice catalog (cached by the API module for the page's lifetime). */
export function useVoiceCallVoices(): {
  data: VoiceCallVoices | null;
  error: unknown;
  find: (id: string | null | undefined) => VoiceCallVoice | undefined;
  /** Ask again after a failed load (a failure is not cached). */
  reload: () => void;
} {
  const [data, setData] = useState<VoiceCallVoices | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    voiceCallApi.voices().then(
      (value) => {
        if (!live) return;
        setData(value);
        setError(null);
      },
      (e) => live && setError(e),
    );
    return () => {
      live = false;
    };
  }, [attempt]);
  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  const find = useCallback(
    (id: string | null | undefined) =>
      id ? data?.voices.find((voice) => voice.id === id) : undefined,
    [data],
  );
  return { data, error, find, reload };
}

const previewUrls = new Map<string, Promise<string>>();

/**
 * Plays one voice sample at a time. Samples need the Bearer token, so each is
 * fetched once as a blob and kept as an object URL for the page's lifetime.
 */
export function usePreviewPlayer(onError?: () => void) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [loading, setLoading] = useState<string | null>(null);
  const request = useRef(0);

  const stop = useCallback(() => {
    request.current++;
    audio.current?.pause();
    setPlaying(null);
    setLoading(null);
  }, []);

  const play = useCallback(
    async (voiceId: string) => {
      const ticket = ++request.current;
      audio.current?.pause();
      setPlaying(null);
      setLoading(voiceId);
      try {
        let url = previewUrls.get(voiceId);
        if (!url) {
          url = voiceCallApi
            .preview(voiceId)
            .then((blob) => URL.createObjectURL(blob));
          previewUrls.set(voiceId, url);
          url.catch(() => previewUrls.delete(voiceId));
        }
        const src = await url;
        if (ticket !== request.current) return;
        const element = (audio.current ??= new Audio());
        element.onended = () => setPlaying(null);
        element.src = src;
        await element.play();
        if (ticket !== request.current) return;
        setPlaying(voiceId);
      } catch {
        if (ticket === request.current) onError?.();
      } finally {
        if (ticket === request.current) setLoading(null);
      }
    },
    [onError],
  );

  useEffect(() => () => audio.current?.pause(), []);
  return { playing, loading, play, stop };
}
