/** Haptic-style feedback via the Vibration API (Android Chrome / Android
 * WebView; a silent no-op on iOS and desktop, which don't implement it).
 * Kept to a few very short, distinct patterns so it reads as a "tick", not
 * a buzz. Never fires when the user asked for reduced motion. */
export type HapticKind = "tap" | "select" | "success" | "warning";

const PATTERNS: Record<HapticKind, number | number[]> = {
  tap: 8,
  select: 5,
  success: [10, 40, 18],
  warning: [24, 60, 24],
};

export function haptic(kind: HapticKind = "tap") {
  try {
    if (typeof navigator === "undefined" || typeof navigator.vibrate !== "function") return;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    navigator.vibrate(PATTERNS[kind]);
  } catch {
    // Some WebViews throw if called without a user gesture — ignore.
  }
}
