import type { MouseEvent } from "react";
import { IconMinus, IconPlus } from "./icons";
import { haptic } from "../lib/haptics";

/** Add button that becomes a stepper. quantity 0 → a round "+" (signal
 * tinted, quiet — the solid signal is reserved for the screen's CTA); ≥1 → an ink pill [− n +] whose number ticks in on each change.
 * Both states keep 44px tap targets. `tone="quiet"` is the cart's variant
 * (surface pill, no morph). */
export function QuantityStepper({
  quantity,
  onIncrement,
  onDecrement,
  label,
  tone = "menu",
}: {
  quantity: number;
  onIncrement: (e: MouseEvent<HTMLButtonElement>) => void;
  onDecrement: () => void;
  /** Item name, for accessible labels ("Add Pad Thai"). */
  label: string;
  tone?: "menu" | "quiet";
}) {
  if (quantity === 0 && tone === "menu") {
    return (
      <button
        type="button"
        onClick={onIncrement}
        aria-label={`Add ${label}`}
        className="pressable h-11 w-11 shrink-0 rounded-full bg-signal-soft text-signal-ink flex items-center justify-center [@media(hover:hover)]:hover:bg-signal [@media(hover:hover)]:hover:text-on-signal"
      >
        <IconPlus size={20} strokeWidth={2.5} />
      </button>
    );
  }
  const pill = tone === "menu" ? "bg-ink text-on-ink animate-pop" : "bg-sunken text-ink";
  return (
    <div className={`shrink-0 inline-flex items-center rounded-full ${pill}`} role="group" aria-label={`${label} quantity`}>
      <button
        type="button"
        onClick={() => {
          haptic("select");
          onDecrement();
        }}
        aria-label={quantity === 1 ? `Remove ${label}` : `One less ${label}`}
        className="pressable h-11 w-11 rounded-full flex items-center justify-center"
      >
        <IconMinus size={18} strokeWidth={2.5} />
      </button>
      <span className="relative w-5 overflow-hidden text-center font-bold tabular-nums" aria-live="polite">
        <span key={quantity} className="block animate-tick">
          {quantity}
        </span>
      </span>
      <button
        type="button"
        onClick={onIncrement}
        aria-label={`One more ${label}`}
        className="pressable h-11 w-11 rounded-full flex items-center justify-center"
      >
        <IconPlus size={18} strokeWidth={2.5} />
      </button>
    </div>
  );
}
