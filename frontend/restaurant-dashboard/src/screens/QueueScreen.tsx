import { useEffect, useRef, useState } from "react";
import { api, ApiError, WS_BASE_URL } from "../lib/api";
import type { Order } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { OrderCard } from "../components/OrderCard";

const STATUS_ORDER: Record<Order["status"], number> = {
  placed: 0,
  confirmed: 1,
  out_for_delivery: 2,
  delivered: 3,
  refused: 3,
  cancelled: 3,
  expired: 3,
};

// Once an order reaches any of these it's gone for good, and the queue
// only ever shows placed/confirmed orders anyway (see the initial GET's
// server-side filter) — a card should disappear the instant one of these
// arrives, not just relabel itself and sit there. delivered added
// alongside the others for the same reason, plus a real one: a card can
// still be locally sitting in this screen's state as out_for_delivery (see
// the comment on that transition not being in this set) when its delivered
// push arrives — without removing it here that WS push would otherwise
// just relabel the card in place instead of clearing it.
const TERMINAL_STATUSES: ReadonlySet<Order["status"]> = new Set(["delivered", "refused", "cancelled", "expired"]);

export function QueueScreen() {
  const { auth } = useAuth();
  const [orders, setOrders] = useState<Order[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    if (!auth) return;
    api
      .listQueue(auth.token)
      .then(setOrders)
      .catch((err) => setError(err instanceof ApiError ? err.detail : "Couldn't load the queue."));
  }, [auth]);

  useEffect(() => {
    if (!auth) return;
    const ws = new WebSocket(`${WS_BASE_URL}/ws/restaurant/${auth.token}/`);
    wsRef.current = ws;

    ws.onopen = () => setConnected(true);
    ws.onclose = () => setConnected(false);
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.event === "order.new") {
        const incoming: Order = msg.order;
        setOrders((prev) => (prev.some((o) => o.id === incoming.id) ? prev : [incoming, ...prev]));
      } else if (msg.event === "order.status_changed") {
        if (TERMINAL_STATUSES.has(msg.status)) {
          // Covers cross-tab sync too: previously only the tab whose own
          // refuse action triggered the REST response removed the card
          // locally (see OrderCard's confirmRefuse) — a second staff tab
          // just sat there re-labelled. Now every tab's WS push removes it,
          // which cancel/expire need anyway since neither has a local
          // dashboard-side action to piggyback the removal on.
          setOrders((prev) => prev.filter((o) => o.id !== msg.id));
        } else {
          setOrders((prev) => prev.map((o) => (o.id === msg.id ? { ...o, status: msg.status } : o)));
        }
      }
    };

    return () => ws.close();
  }, [auth]);

  const handleUpdated = (updated: Order) => {
    setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
  };

  const handleRemoved = (orderId: number) => {
    setOrders((prev) => prev.filter((o) => o.id !== orderId));
  };

  const sortedOrders = [...orders].sort((a, b) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status] || a.placed_at.localeCompare(b.placed_at));

  return (
    <>
      <p className="text-xs text-navy/40 flex items-center gap-1.5 mb-3">
        <span className={`inline-block h-1.5 w-1.5 rounded-full ${connected ? "bg-healthy-green" : "bg-navy/20"}`} />
        {connected ? "Live" : "Connecting…"}
      </p>

      {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

      {sortedOrders.length === 0 && !error && (
        <p className="text-center text-navy/40 py-16">No active orders right now.</p>
      )}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {sortedOrders.map((order) => (
          <OrderCard key={order.id} order={order} onUpdated={handleUpdated} onRemoved={handleRemoved} />
        ))}
      </div>
    </>
  );
}
