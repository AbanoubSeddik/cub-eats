import { useEffect, useRef, useState } from "react";
import { haptic } from "../lib/haptics";

const THRESHOLD = 72; // px of (damped) pull that triggers a refresh
const MAX_PULL = 110;

/** Pull-to-refresh for a whole screen: only engages when the page is
 * scrolled to the very top and the finger moves down. The browser's own
 * pull-to-refresh is disabled app-wide (`overscroll-behavior-y: none` on
 * body), so this is the only one. Touch only — mouse/keyboard users have
 * nothing to pull, and every screen that uses this also refreshes on its
 * own when re-opened. */
export function usePullToRefresh(onRefresh: () => Promise<unknown>) {
  const [pull, setPull] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const startY = useRef<number | null>(null);
  const pullRef = useRef(0);
  const busy = useRef(false);
  const armed = useRef(false);
  const cb = useRef(onRefresh);
  cb.current = onRefresh;

  useEffect(() => {
    const onStart = (e: TouchEvent) => {
      if (busy.current || window.scrollY > 0 || e.touches.length !== 1) return;
      startY.current = e.touches[0].clientY;
      armed.current = false;
    };
    const onMove = (e: TouchEvent) => {
      if (startY.current === null) return;
      const dy = e.touches[0].clientY - startY.current;
      if (dy <= 0 || window.scrollY > 0) {
        pullRef.current = 0;
        setPull(0);
        return;
      }
      const damped = Math.min(MAX_PULL, dy * 0.5);
      pullRef.current = damped;
      setPull(damped);
      if (damped >= THRESHOLD && !armed.current) {
        armed.current = true;
        haptic("select");
      } else if (damped < THRESHOLD) armed.current = false;
    };
    const onEnd = async () => {
      if (startY.current === null) return;
      startY.current = null;
      if (pullRef.current >= THRESHOLD && !busy.current) {
        busy.current = true;
        setRefreshing(true);
        setPull(THRESHOLD * 0.75);
        try {
          await cb.current();
        } finally {
          busy.current = false;
          setRefreshing(false);
          pullRef.current = 0;
          setPull(0);
        }
      } else {
        pullRef.current = 0;
        setPull(0);
      }
    };
    window.addEventListener("touchstart", onStart, { passive: true });
    window.addEventListener("touchmove", onMove, { passive: true });
    window.addEventListener("touchend", onEnd);
    window.addEventListener("touchcancel", onEnd);
    return () => {
      window.removeEventListener("touchstart", onStart);
      window.removeEventListener("touchmove", onMove);
      window.removeEventListener("touchend", onEnd);
      window.removeEventListener("touchcancel", onEnd);
    };
  }, []);

  return { pull, refreshing, progress: Math.min(1, pull / THRESHOLD) };
}
