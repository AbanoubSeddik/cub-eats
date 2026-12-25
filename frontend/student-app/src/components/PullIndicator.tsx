/** Visual for usePullToRefresh: a small dial that fills as you pull and
 * spins while refreshing. Takes no layout space when idle. */
export function PullIndicator({ pull, progress, refreshing }: { pull: number; progress: number; refreshing: boolean }) {
  if (pull <= 0 && !refreshing) return null;
  const r = 9;
  const c = 2 * Math.PI * r;
  return (
    <div className="flex justify-center overflow-hidden" style={{ height: pull }} aria-live="polite">
      <div className="self-end mb-2 h-9 w-9 rounded-full bg-surface shadow-card flex items-center justify-center">
        <svg width="22" height="22" viewBox="0 0 22 22" className={refreshing ? "animate-spin" : ""} aria-hidden="true">
          <circle cx="11" cy="11" r={r} fill="none" stroke="currentColor" strokeOpacity="0.12" strokeWidth="2.5" className="text-ink" />
          <circle
            cx="11"
            cy="11"
            r={r}
            fill="none"
            strokeWidth="2.5"
            strokeLinecap="round"
            className="stroke-signal"
            strokeDasharray={c}
            strokeDashoffset={refreshing ? c * 0.7 : c * (1 - progress)}
            transform="rotate(-90 11 11)"
          />
        </svg>
        {refreshing && <span className="sr-only">Refreshing</span>}
      </div>
    </div>
  );
}
