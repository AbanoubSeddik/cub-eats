import { Fragment } from "react";
import type { OrderStatus } from "../lib/types";

const STEPS: { status: OrderStatus; label: string }[] = [
  { status: "placed", label: "Placed" },
  { status: "confirmed", label: "Confirmed" },
  { status: "out_for_delivery", label: "Out for delivery" },
  { status: "delivered", label: "Delivered" },
];

// Same semantic mapping as StatusChip: confirmed/out_for_delivery = green,
// placed = yellow, future = unfilled outline.
function dotColor(index: number, currentIndex: number, currentStatus: OrderStatus): string | null {
  if (index < currentIndex) return "var(--color-healthy-green)";
  if (index === currentIndex) {
    return currentStatus === "placed" ? "var(--color-shiny-yellow)" : "var(--color-healthy-green)";
  }
  return null;
}

/** The route-fill metaphor from CLAUDE.md's design system: a single line
 * that fills in as the order advances, not steps ticking off. Each
 * WS-pushed status change re-renders this with a new `status`, and the CSS
 * transition on the fill segments' transform animates the change — no
 * animation-on-first-mount, since a transition only fires when a value
 * actually changes after the element already exists. */
export function RouteProgress({ status }: { status: OrderStatus }) {
  const currentIndex = STEPS.findIndex((s) => s.status === status);

  return (
    <div className="mb-8">
      <div className="flex items-center">
        {STEPS.map((step, i) => {
          const color = dotColor(i, currentIndex, status);
          const isCurrent = i === currentIndex;
          return (
            <Fragment key={step.status}>
              <span
                className={`h-3.5 w-3.5 shrink-0 rounded-full border-2 transition-colors duration-300 ${isCurrent ? "animate-pulse" : ""}`}
                style={{
                  backgroundColor: color ?? "transparent",
                  borderColor: color ?? "var(--color-navy)",
                  opacity: color ? 1 : 0.2,
                }}
              />
              {i < STEPS.length - 1 && (
                <div className="flex-1 h-1 mx-1.5 rounded-full bg-navy/10 overflow-hidden">
                  <div
                    className="h-full w-full origin-left rounded-full bg-healthy-green transition-transform duration-[280ms] ease-out"
                    style={{ transform: i < currentIndex ? "scaleX(1)" : "scaleX(0)" }}
                  />
                </div>
              )}
            </Fragment>
          );
        })}
      </div>
      <div className="flex justify-between mt-2">
        {STEPS.map((step, i) => (
          <span
            key={step.status}
            className={`text-xs ${i <= currentIndex ? "text-navy font-medium" : "text-navy/35"} ${
              i === 0 ? "text-left" : i === STEPS.length - 1 ? "text-right" : "text-center"
            }`}
          >
            {step.label}
          </span>
        ))}
      </div>
    </div>
  );
}
