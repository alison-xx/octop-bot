import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";
import styles from "./voiceCall.module.less";

const MARGIN = 16;
/** On a phone the bottom right is the send button: start under the header. */
const PHONE_WIDTH = 640;
const PHONE_TOP = 72;

/** Where the dock was left, so minimizing again puts it back there. */
let remembered: { side: "left" | "right"; top: number } | null = null;

function clamp(value: number, min: number, max: number) {
  return Math.min(Math.max(value, min), Math.max(min, max));
}

/**
 * The small call window inside the page, for browsers without Document
 * Picture-in-Picture (Safari, Firefox, phones) and the desktop shell. It sits
 * bottom right (top right on a phone), can be dragged by anything but its
 * buttons, and snaps to the nearer side when let go.
 */
export default function CallDock({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const [dragging, setDragging] = useState(false);
  const grab = useRef<{ dx: number; dy: number; id: number } | null>(null);

  const place = useCallback((side: "left" | "right", top: number | null) => {
    const el = box.current;
    if (!el) return;
    const { offsetWidth: w, offsetHeight: h } = el;
    const maxTop = window.innerHeight - h - MARGIN;
    const left = side === "left" ? MARGIN : window.innerWidth - w - MARGIN;
    const start = window.innerWidth <= PHONE_WIDTH ? PHONE_TOP : maxTop;
    const nextTop = clamp(top ?? start, MARGIN, maxTop);
    remembered = { side, top: nextTop };
    setPos({ left: Math.max(MARGIN, left), top: nextTop });
  }, []);

  useLayoutEffect(() => {
    place(remembered?.side ?? "right", remembered?.top ?? null);
  }, [place]);

  // The panel's buttons are gone: keyboard focus moves to "back to the call".
  useEffect(() => {
    box.current?.querySelector("button")?.focus({ preventScroll: true });
  }, []);

  // Keep it on screen when the window shrinks or rotates.
  useEffect(() => {
    const onResize = () =>
      place(remembered?.side ?? "right", remembered?.top ?? null);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [place]);

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0 || !pos) return;
    if ((event.target as Element).closest("button")) return;
    grab.current = {
      dx: event.clientX - pos.left,
      dy: event.clientY - pos.top,
      id: event.pointerId,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
    setDragging(true);
  };
  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const g = grab.current;
    const el = box.current;
    if (!g || g.id !== event.pointerId || !el) return;
    setPos({
      left: clamp(
        event.clientX - g.dx,
        MARGIN,
        window.innerWidth - el.offsetWidth - MARGIN,
      ),
      top: clamp(
        event.clientY - g.dy,
        MARGIN,
        window.innerHeight - el.offsetHeight - MARGIN,
      ),
    });
  };
  const onPointerUp = (event: ReactPointerEvent<HTMLDivElement>) => {
    const g = grab.current;
    const el = box.current;
    if (!g || g.id !== event.pointerId || !el || !pos) return;
    grab.current = null;
    setDragging(false);
    const middle = pos.left + el.offsetWidth / 2;
    place(middle < window.innerWidth / 2 ? "left" : "right", pos.top);
  };

  return (
    <div
      ref={box}
      className={styles.dock}
      data-dragging={dragging || undefined}
      style={
        pos
          ? { left: pos.left, top: pos.top }
          : { right: MARGIN, bottom: MARGIN, visibility: "hidden" }
      }
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
    >
      {children}
    </div>
  );
}
