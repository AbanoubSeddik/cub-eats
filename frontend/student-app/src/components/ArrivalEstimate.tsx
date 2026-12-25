import type { Order } from "../lib/types";
import { formatSlot } from "../lib/slotTime";

// Campus wall-clock time (Europe/Berlin), same as every other time in the app.
const clockFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Berlin", hour: "2-digit", minute: "2-digit" });
const clock = (iso: string) => clockFmt.format(new Date(iso));

/** Answers "when will it arrive?" once the restaurant has accepted:
 *  "Ready around 19:40 · arriving ~19:55" (ASAP) or "Scheduled for Today
 *  20:00" (slot order). Both times come from the backend (ready_at is the
 *  kitchen's own estimate, estimated_delivery_at adds the straight-line
 *  travel — see apps/orders/eta.py) and update live over the order socket.
 *  Out for delivery, the live driver ETA in the banner takes over; this
 *  only fills in "arriving ~…" until the driver's first position arrives.
 *  Rendered inside the tracking ticket (on-ticket colours). */
export function ArrivalEstimate({ order, hasLiveDriverEta }: { order: Order; hasLiveDriverEta: boolean }) {
  if (order.status === "confirmed") {
    if (order.scheduled_for) {
      return (
        <p className="text-body font-semibold text-on-ticket" data-testid="arrival-estimate">
          Scheduled for {formatSlot(order.scheduled_for)}
          {order.ready_at && <span className="block text-sm font-normal text-on-ticket/65">Kitchen ready around {clock(order.ready_at)}</span>}
        </p>
      );
    }
    if (!order.ready_at) return null;
    return (
      <p className="text-body font-semibold text-on-ticket" data-testid="arrival-estimate">
        Ready around {clock(order.ready_at)}
        {order.estimated_delivery_at && <> · arriving ~{clock(order.estimated_delivery_at)}</>}
      </p>
    );
  }
  if (order.status === "out_for_delivery" && !hasLiveDriverEta && order.estimated_delivery_at) {
    return (
      <p className="text-body font-semibold text-on-ticket" data-testid="arrival-estimate">
        Arriving ~{clock(order.estimated_delivery_at)}
      </p>
    );
  }
  return null;
}
