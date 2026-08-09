import { useEffect, useRef, useState } from "react";
import { api, ApiError, WS_BASE_URL } from "../lib/api";
import type { Order } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { OrderCard } from "../components/OrderCard";

const STATUS_ORDER: Record<Order["status"], number> = {
  placed: 0,
  confirmed: 1,
  out_for_delivery: 2,
  refused: 3,
};

export function QueueScreen() {
  const { auth, logout } = useAuth();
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
        setOrders((prev) => prev.map((o) => (o.id === msg.id ? { ...o, status: msg.status } : o)));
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
    <div className="min-h-screen bg-neutral-50">
      <header className="sticky top-0 z-10 bg-white border-b border-neutral-200">
        <div className="mx-auto max-w-5xl flex items-center justify-between px-4 py-3">
          <div>
            <h1 className="font-extrabold text-lg text-brand">{auth?.restaurantName ?? "CUB Eats"}</h1>
            <p className="text-xs text-neutral-400 flex items-center gap-1.5">
              <span className={`inline-block h-1.5 w-1.5 rounded-full ${connected ? "bg-emerald-500" : "bg-neutral-300"}`} />
              {connected ? "Live" : "Connecting…"}
            </p>
          </div>
          <button onClick={logout} className="text-sm text-neutral-500">
            Log out
          </button>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-6">
        {error && <p className="text-sm text-red-600 mb-4">{error}</p>}

        {sortedOrders.length === 0 && !error && (
          <p className="text-center text-neutral-400 py-16">No active orders right now.</p>
        )}

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {sortedOrders.map((order) => (
            <OrderCard key={order.id} order={order} onUpdated={handleUpdated} onRemoved={handleRemoved} />
          ))}
        </div>
      </main>
    </div>
  );
}
