import { useEffect, useRef, useState } from "react";
import { api, ApiError, WS_BASE_URL } from "../lib/api";
import type { Order } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { OrderCard } from "../components/OrderCard";
import { RushHourAlertPanel } from "../components/RushHourAlertPanel";

const STATUS_ORDER: Record<Order["status"], number> = {
  placed: 0,
  confirmed: 1,
  out_for_delivery: 2,
  refused: 3,
  cancelled: 3,
  expired: 3,
};

// Once an order reaches any of these it's gone for good, and the queue
// only ever shows placed/confirmed orders anyway (see the initial GET's
// server-side filter) — a card should disappear the instant one of these
// arrives, not just relabel itself and sit there.
const TERMINAL_STATUSES: ReadonlySet<Order["status"]> = new Set(["refused", "cancelled", "expired"]);

export function QueueScreen() {
  const { auth, logout } = useAuth();
  const [orders, setOrders] = useState<Order[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const [isActive, setIsActive] = useState<boolean | null>(null);
  const [togglingActive, setTogglingActive] = useState(false);
  const [showAlertPanel, setShowAlertPanel] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    if (!auth) return;
    api
      .listQueue(auth.token)
      .then(setOrders)
      .catch((err) => setError(err instanceof ApiError ? err.detail : "Couldn't load the queue."));
    api.whoAmI(auth.token).then((me) => setIsActive(me.is_active)).catch(() => {});
  }, [auth]);

  const toggleActive = async () => {
    if (!auth || isActive === null || togglingActive) return;
    const next = !isActive;
    setTogglingActive(true);
    try {
      const result = await api.setActive(auth.token, next);
      setIsActive(result.is_active);
    } catch {
      // leave isActive unchanged — the toggle just visually snaps back
    } finally {
      setTogglingActive(false);
    }
  };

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
    <div className="min-h-screen bg-light-grey">
      <header className="sticky top-0 z-10 bg-white border-b border-navy/10">
        <div className="mx-auto max-w-5xl flex items-center justify-between px-4 py-3">
          <div>
            <h1 className="text-title text-navy">{auth?.restaurantName ?? "CUB Eats"}</h1>
            <p className="text-xs text-navy/40 flex items-center gap-1.5">
              <span className={`inline-block h-1.5 w-1.5 rounded-full ${connected ? "bg-healthy-green" : "bg-navy/20"}`} />
              {connected ? "Live" : "Connecting…"}
            </p>
          </div>
          <div className="flex items-center gap-3">
            {/* Self-service open/closed toggle — the whole point per
                CLAUDE.md is that staff don't need Django admin for this.
                Neutral grey/green rather than a Diversity-Red "closed"
                state: closing is a routine daily action here, not a
                destructive one. */}
            {isActive !== null && (
              <button
                onClick={toggleActive}
                disabled={togglingActive}
                className={`flex items-center gap-2 rounded-full pl-1 pr-3 py-1 text-sm font-medium border transition-colors duration-150 disabled:opacity-50 ${
                  isActive ? "border-healthy-green/30 text-healthy-green" : "border-navy/20 text-navy/50"
                }`}
              >
                <span
                  className={`flex h-6 w-11 items-center rounded-full p-0.5 transition-colors duration-150 ${isActive ? "bg-healthy-green" : "bg-navy/20"}`}
                >
                  <span className={`h-5 w-5 rounded-full bg-white shadow transition-transform duration-150 ${isActive ? "translate-x-5" : "translate-x-0"}`} />
                </span>
                {isActive ? "Open" : "Closed"}
              </button>
            )}
            {/* Rush hour alert: restaurant-triggered, immediate, no
                discount (see CLAUDE.md's Rush hour alerts + Deals/Offers
                section) — a push nudge campus-wide, distinct from the
                open/closed toggle above. */}
            <button
              onClick={() => setShowAlertPanel((v) => !v)}
              className="text-sm font-medium text-mobility-blue"
            >
              Rush hour alert
            </button>
            <button onClick={logout} className="text-sm text-navy/60">
              Log out
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-4">
        {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

        {showAlertPanel && auth && (
          <RushHourAlertPanel token={auth.token} onClose={() => setShowAlertPanel(false)} />
        )}

        {sortedOrders.length === 0 && !error && (
          <p className="text-center text-navy/40 py-16">No active orders right now.</p>
        )}

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {sortedOrders.map((order) => (
            <OrderCard key={order.id} order={order} onUpdated={handleUpdated} onRemoved={handleRemoved} />
          ))}
        </div>
      </main>
    </div>
  );
}
