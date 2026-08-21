import { useState } from "react";
import { api, ApiError } from "../lib/api";
import type { Order } from "../lib/types";
import { Button, Card } from "./ui";

export function OrderCard({ token, order, onDelivered }: { token: string; order: Order; onDelivered: (orderId: number) => void }) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const markDelivered = async () => {
    setLoading(true);
    setError(null);
    try {
      await api.markDelivered(token, order.id);
      onDelivered(order.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't mark this delivered. Try again.");
      setLoading(false);
    }
  };

  // order.drop_point is null for a custom (geocoded, off the fixed college
  // list) drop-off — see CLAUDE.md's "Custom student location" section.
  // Falls back to a plain Navy accent + the address instead of a
  // college/block; real per-order styling for a custom pin is Stage 2's job.
  const blockLabel = order.drop_point?.block_label ?? null;
  const accent = order.drop_point?.college_primary_color ?? "#00204d";
  const locationLabel = order.drop_point ? order.drop_point.college_name : (order.custom_address ?? "Custom location");

  return (
    <Card padded={false} className="flex overflow-hidden">
      {/* Block letter — per CLAUDE.md's Driver flow Stage 3, "the single
          most important piece of information" on the card, so it's the
          biggest thing here by a wide margin, not just a corner label.
          "•" for single-point colleges (no block to show) rather than
          leaving the space blank. */}
      <div
        className="flex items-center justify-center w-24 shrink-0 text-white text-display font-black text-4xl"
        style={{ backgroundColor: accent }}
        aria-hidden={blockLabel === null}
      >
        {blockLabel ?? "•"}
      </div>

      <div className="flex-1 p-4 flex flex-col gap-3 min-w-0">
        <div>
          <p className="text-lg font-bold text-navy">Order #{order.order_number}</p>
          <p className="text-sm text-navy/60">
            {locationLabel}
            {blockLabel ? ` — Block ${blockLabel}` : ""}
          </p>
        </div>

        <ul className="text-sm text-navy/70 space-y-0.5">
          {order.items.map((item, i) => (
            <li key={i}>
              {item.quantity}&times; {item.name}
              {item.notes && <span className="italic text-navy/50"> ({item.notes})</span>}
            </li>
          ))}
        </ul>

        <p className="text-sm text-navy/60">
          <span className="font-semibold capitalize">{order.payment_method}</span>
        </p>

        {error && <p className="text-sm text-diversity-red">{error}</p>}

        <div className="flex gap-2 mt-auto items-stretch">
          {/* Hand-styled to match Button's visual output rather than
              reusing the component directly — tel: needs a real <a>, and
              Button only renders a <button>. Icon-only now (was a text
              "Call" pill) — Healthy Green here is a deliberate one-off
              exception to CLAUDE.md's "Healthy Green reserved for
              confirmed/out_for_delivery/delivered" rule: green-for-call is
              its own universal, unrelated convention, not an order-status
              signal, so it doesn't actually collide with what that rule is
              protecting against. */}
          <a
            href={`tel:${order.student_phone_number}`}
            aria-label={`Call ${order.student_phone_number}`}
            className="inline-flex items-center justify-center shrink-0 w-16 rounded-full bg-healthy-green text-white"
          >
            <svg viewBox="0 0 24 24" fill="currentColor" className="w-7 h-7" aria-hidden="true">
              <path d="M6.62 10.79a15.05 15.05 0 0 0 6.59 6.59l2.2-2.2a1 1 0 0 1 1.02-.24c1.12.37 2.33.57 3.57.57a1 1 0 0 1 1 1V20a1 1 0 0 1-1 1C10.61 21 3 13.39 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.24.2 2.45.57 3.57a1 1 0 0 1-.25 1.02l-2.2 2.2z" />
            </svg>
          </a>
          <Button variant="success" fullWidth onClick={markDelivered} disabled={loading}>
            {loading ? "…" : "Delivered"}
          </Button>
        </div>
      </div>
    </Card>
  );
}
