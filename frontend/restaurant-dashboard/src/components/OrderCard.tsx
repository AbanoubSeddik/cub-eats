import { useState } from "react";
import { api, ApiError } from "../lib/api";
import type { Order } from "../lib/types";
import { useAuth } from "../context/AuthContext";

export function OrderCard({ order, onUpdated, onRemoved }: { order: Order; onUpdated: (order: Order) => void; onRemoved: (orderId: number) => void }) {
  const { auth } = useAuth();
  const [refusing, setRefusing] = useState(false);
  const [reason, setReason] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!auth) return null;
  const token = auth.token;

  const runAction = async (action: () => Promise<Order>) => {
    setError(null);
    setLoading(true);
    try {
      const updated = await action();
      onUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Something went wrong. Try again.");
    } finally {
      setLoading(false);
    }
  };

  const confirmRefuse = async () => {
    setError(null);
    setLoading(true);
    try {
      await api.refuseOrder(token, order.id, reason.trim());
      onRemoved(order.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Something went wrong. Try again.");
      setLoading(false);
    }
  };

  const dropOffLabel = order.drop_point.block_label
    ? `${order.drop_point.college_name} — Block ${order.drop_point.block_label}`
    : order.drop_point.college_name;

  return (
    <div className="rounded-2xl border border-neutral-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-lg font-bold text-neutral-900">Order #{order.order_number}</h3>
        <StatusBadge status={order.status} />
      </div>

      <p className="text-sm text-neutral-500 mb-3">
        {dropOffLabel} &middot; pay {order.payment_method} on delivery
      </p>

      <ul className="text-sm text-neutral-800 space-y-1 mb-4">
        {order.items.map((item, i) => (
          <li key={i} className="flex justify-between">
            <span>
              {item.quantity}&times; {item.name}
            </span>
            <span className="text-neutral-500">&euro;{item.price}</span>
          </li>
        ))}
      </ul>

      {error && <p className="text-sm text-red-600 mb-3">{error}</p>}

      {refusing ? (
        <div>
          <textarea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Reason (optional) — e.g. out of stock"
            rows={2}
            className="w-full rounded-lg border border-neutral-300 px-3 py-2 text-sm mb-1 focus:outline-none focus:ring-2 focus:ring-red-400"
          />
          <p className="text-xs text-neutral-400 mb-3">
            Student will see: "{`${reason.trim()} Please place a new order :)`.trim()}"
          </p>
          <div className="flex gap-2">
            <button
              onClick={() => setRefusing(false)}
              disabled={loading}
              className="flex-1 py-2.5 rounded-full border border-neutral-300 font-medium text-neutral-700"
            >
              Cancel
            </button>
            <button
              onClick={confirmRefuse}
              disabled={loading}
              className="flex-1 py-2.5 rounded-full bg-red-600 text-white font-semibold disabled:opacity-60"
            >
              {loading ? "Refusing…" : "Confirm refuse"}
            </button>
          </div>
        </div>
      ) : order.status === "placed" ? (
        <div className="flex gap-2">
          <button
            onClick={() => setRefusing(true)}
            disabled={loading}
            className="flex-1 py-2.5 rounded-full border border-red-300 text-red-600 font-semibold disabled:opacity-60"
          >
            Refuse
          </button>
          <button
            onClick={() => runAction(() => api.acceptOrder(token, order.id))}
            disabled={loading}
            className="flex-1 py-2.5 rounded-full bg-brand text-white font-semibold disabled:opacity-60"
          >
            {loading ? "Accepting…" : "Accept"}
          </button>
        </div>
      ) : order.status === "confirmed" ? (
        <button
          onClick={() => runAction(() => api.outForDelivery(token, order.id))}
          disabled={loading}
          className="w-full py-2.5 rounded-full bg-brand text-white font-semibold disabled:opacity-60"
        >
          {loading ? "Updating…" : "Out for Delivery"}
        </button>
      ) : (
        <p className="text-sm text-center text-neutral-400 py-1">No further action needed.</p>
      )}
    </div>
  );
}

function StatusBadge({ status }: { status: Order["status"] }) {
  const styles: Record<Order["status"], string> = {
    placed: "bg-amber-100 text-amber-800",
    confirmed: "bg-blue-100 text-blue-800",
    out_for_delivery: "bg-emerald-100 text-emerald-800",
    refused: "bg-neutral-200 text-neutral-600",
  };
  const labels: Record<Order["status"], string> = {
    placed: "New",
    confirmed: "Confirmed",
    out_for_delivery: "Out for delivery",
    refused: "Refused",
  };
  return <span className={`text-xs font-semibold px-2.5 py-1 rounded-full ${styles[status]}`}>{labels[status]}</span>;
}
