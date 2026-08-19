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

  const blockLabel = order.drop_point.block_label;
  const accent = order.drop_point.college_primary_color;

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
            {order.drop_point.college_name}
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
          Pay <span className="font-semibold capitalize">{order.payment_method}</span> on arrival
        </p>

        {error && <p className="text-sm text-diversity-red">{error}</p>}

        <div className="flex gap-2 mt-auto">
          {/* Hand-styled to match Button's visual output rather than
              reusing the component directly — tel: needs a real <a>, and
              Button only renders a <button>. */}
          <a
            href={`tel:${order.student_phone_number}`}
            className="flex-1 inline-flex items-center justify-center gap-2 rounded-full font-bold px-8 py-4 text-lg bg-transparent text-navy border-2 border-navy/25"
          >
            Call
          </a>
          <Button variant="success" fullWidth onClick={markDelivered} disabled={loading}>
            {loading ? "…" : "Delivered"}
          </Button>
        </div>
      </div>
    </Card>
  );
}
