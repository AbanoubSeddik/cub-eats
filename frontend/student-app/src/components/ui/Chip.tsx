import type { ReactNode } from "react";
import { haptic } from "../../lib/haptics";

interface ChipProps {
  selected: boolean;
  onClick: () => void;
  children: ReactNode;
  count?: number;
}

/** Filter / segmented choice pill. Selected = ink fill (a choice, not a
 * call to action — signal stays reserved for the CTA). */
export function Chip({ selected, onClick, children, count }: ChipProps) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={() => {
        haptic("select");
        onClick();
      }}
      className={`pressable shrink-0 inline-flex items-center gap-1.5 min-h-10 rounded-full px-4 text-sm font-semibold whitespace-nowrap ${
        selected ? "bg-ink text-on-ink" : "bg-surface text-ink shadow-[inset_0_0_0_1px_color-mix(in_srgb,var(--color-ink)_12%,transparent)]"
      }`}
    >
      {children}
      {count !== undefined && <span className={`tabular-nums text-xs ${selected ? "opacity-70" : "text-ink/50"}`}>{count}</span>}
    </button>
  );
}
