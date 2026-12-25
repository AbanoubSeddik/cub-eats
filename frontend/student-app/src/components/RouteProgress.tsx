import { Fragment } from "react";
import type { OrderStatus } from "../lib/types";

const STEPS: { status: OrderStatus; label: string }[] = [
  { status: "placed", label: "Sent" },
  { status: "confirmed", label: "Cooking" },
  { status: "out_for_delivery", label: "On the way" },
  { status: "delivered", label: "Delivered" },
];

/** The order's route, drawn on the dark ticket: four stops joined by a
 * track that fills with sticker yellow as the order advances. The current
 * stop pulses (paused under reduced motion). Fill segments animate their
 * transform only on a real status change (CSS transitions don't run on
 * first paint), so a WS push visibly "moves" the order along. */
export function RouteProgress({ status }: { status: OrderStatus }) {
  const currentIndex = STEPS.findIndex((s) => s.status === status);

  return (
    <div aria-label={`Progress: ${STEPS[currentIndex]?.label ?? status}`} role="img">
      <div className="flex items-center">
        {STEPS.map((step, i) => {
          const done = i < currentIndex || (i === currentIndex && status === "delivered");
          const current = i === currentIndex && status !== "delivered";
          return (
            <Fragment key={step.status}>
              <span
                className={`relative h-4 w-4 shrink-0 rounded-full transition-colors duration-300 ${
                  done ? "bg-sticker" : current ? "bg-sticker text-sticker animate-live" : "bg-on-ticket/15"
                }`}
              >
                {done && (
                  <svg viewBox="0 0 16 16" className="absolute inset-0 text-on-sticker" aria-hidden="true">
                    <path d="M4.5 8.2 7 10.5l4.5-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                )}
              </span>
              {i < STEPS.length - 1 && (
                <div className="flex-1 h-1.5 mx-1 rounded-full bg-on-ticket/12 overflow-hidden">
                  <div
                    className="h-full w-full origin-left rtl:origin-right rounded-full bg-sticker transition-transform duration-500 ease-[var(--ease-out)]"
                    style={{ transform: i < currentIndex ? "scaleX(1)" : "scaleX(0)" }}
                  />
                </div>
              )}
            </Fragment>
          );
        })}
      </div>
      <div className="grid grid-cols-4 mt-2.5">
        {STEPS.map((step, i) => (
          <span
            key={step.status}
            className={`text-xs ${i <= currentIndex ? "text-on-ticket font-semibold" : "text-on-ticket/45"} ${
              i === 0 ? "text-start" : i === STEPS.length - 1 ? "text-end" : "text-center"
            }`}
          >
            {step.label}
          </span>
        ))}
      </div>
    </div>
  );
}
