import { useEffect, useState } from "react";
import { api, ApiError, WS_BASE_URL } from "../lib/api";
import type { Order } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { OrderCard } from "../components/OrderCard";

interface CollegeGroup {
  collegeId: number;
  collegeName: string;
  collegeColor: string;
  orders: Order[];
}

function groupByCollege(orders: Order[]): CollegeGroup[] {
  const groups = new Map<number, CollegeGroup>();
  for (const order of orders) {
    const dp = order.drop_point;
    let group = groups.get(dp.college_id);
    if (!group) {
      group = { collegeId: dp.college_id, collegeName: dp.college_name, collegeColor: dp.college_primary_color, orders: [] };
      groups.set(dp.college_id, group);
    }
    group.orders.push(order);
  }
  const result = Array.from(groups.values());
  // Sorted by block within a college — nulls (single-point colleges) first,
  // since there's nothing to sort them against.
  for (const group of result) {
    group.orders.sort((a, b) => (a.drop_point.block_label ?? "").localeCompare(b.drop_point.block_label ?? ""));
  }
  result.sort((a, b) => a.collegeName.localeCompare(b.collegeName));
  return result;
}

// Minimal, high-contrast, one screen — a driver is using this one-handed,
// outdoors, possibly on a bike/scooter (see CLAUDE.md's Driver flow
// Stage 3). No tabs, no secondary navigation, nothing to configure.
export function OrdersScreen() {
  const { auth, logout } = useAuth();
  const [orders, setOrders] = useState<Order[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!auth) return;
    api
      .listMyOrders(auth.token)
      .then(setOrders)
      .catch((err) => setError(err instanceof ApiError ? err.detail : "Couldn't load your orders."));
  }, [auth]);

  useEffect(() => {
    if (!auth) return;
    const ws = new WebSocket(`${WS_BASE_URL}/ws/driver/${auth.token}/`);

    ws.onopen = () => setConnected(true);
    ws.onclose = () => setConnected(false);
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.event === "order.updated") {
        const incoming: Order = msg.order;
        if (incoming.status === "out_for_delivery") {
          // A fresh batch-dispatch — add it if new, or replace it if this
          // is a re-push of one already on screen (harmless either way).
          setOrders((prev) => (prev.some((o) => o.id === incoming.id) ? prev.map((o) => (o.id === incoming.id ? incoming : o)) : [...prev, incoming]));
        } else {
          // Delivered (or anything else no longer out_for_delivery) —
          // covers a second device marking it delivered, for consistency.
          setOrders((prev) => prev.filter((o) => o.id !== incoming.id));
        }
      }
    };

    return () => ws.close();
  }, [auth]);

  const handleDelivered = (orderId: number) => {
    setOrders((prev) => prev.filter((o) => o.id !== orderId));
  };

  if (!auth) return null;

  const groups = groupByCollege(orders);

  return (
    <div className="min-h-screen bg-light-grey">
      <header className="sticky top-0 z-10 bg-white border-b border-navy/10 px-page py-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className={`inline-block h-2 w-2 rounded-full ${connected ? "bg-healthy-green" : "bg-navy/20"}`} />
          <span className="text-base font-bold text-navy">{auth.driverName}</span>
        </div>
        <button onClick={logout} className="text-sm text-navy/50 font-medium">
          Log out
        </button>
      </header>

      <main className="px-page py-page pb-12">
        {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

        {groups.length === 0 && !error && (
          <p className="text-center text-navy/40 py-16 text-lg">No orders assigned right now.</p>
        )}

        <div className="space-y-6">
          {groups.map((group) => (
            <section key={group.collegeId}>
              <h2 className="text-title mb-2" style={{ color: group.collegeColor }}>
                {group.collegeName}
              </h2>
              <div className="space-y-3">
                {group.orders.map((order) => (
                  <OrderCard key={order.id} token={auth.token} order={order} onDelivered={handleDelivered} />
                ))}
              </div>
            </section>
          ))}
        </div>
      </main>
    </div>
  );
}
