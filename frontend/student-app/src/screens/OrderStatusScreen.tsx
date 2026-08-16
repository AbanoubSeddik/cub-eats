import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, WS_BASE_URL } from "../lib/api";
import type { Order } from "../lib/types";
import { Button, Card, StatusChip } from "../components/ui";
import { RouteProgress } from "../components/RouteProgress";
import { OutForDeliveryBanner } from "../components/OutForDeliveryBanner";

export function OrderStatusScreen() {
  const { id } = useParams<{ id: string }>();
  const orderId = Number(id);
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [wsStatus, setWsStatus] = useState<"connecting" | "connected" | "reconnecting">("connecting");
  const wsRef = useRef<WebSocket | null>(null);
  const permissionRequestedRef = useRef(false);
  const notifiedRef = useRef(false);

  useEffect(() => {
    api
      .getOrder(orderId)
      .then(setOrder)
      .catch(() => setError("Couldn't load this order."));
  }, [orderId]);

  // No reconnect meant a dropped connection (phone locks, wifi blip) left
  // tracking silently stalled with no way to recover short of a manual
  // reload. Reconnects with capped exponential backoff and re-fetches the
  // order on each reconnect, since a status change that arrived while
  // disconnected would otherwise never be reflected.
  useEffect(() => {
    let active = true;
    let socket: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;

    const connect = () => {
      if (!active) return;
      socket = new WebSocket(`${WS_BASE_URL}/ws/orders/${orderId}/`);
      wsRef.current = socket;

      socket.onopen = () => {
        attempt = 0;
        setWsStatus("connected");
        api.getOrder(orderId).then(setOrder).catch(() => {});
      };

      socket.onmessage = (event) => {
        const msg = JSON.parse(event.data);
        if (msg.event === "order.status_changed") {
          // Also carries refund_status: refusing an order triggers an
          // auto-refund attempt right after the status itself changes (see
          // backend services.py), so a second push often follows within a
          // second or two once that attempt resolves.
          setOrder((prev) => (prev ? { ...prev, status: msg.status, refund_status: msg.refund_status } : prev));
        }
      };

      socket.onclose = () => {
        if (!active) return;
        setWsStatus("reconnecting");
        const delay = Math.min(1000 * 2 ** attempt, 15000);
        attempt += 1;
        reconnectTimer = setTimeout(connect, delay);
      };
    };

    connect();

    return () => {
      active = false;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      socket?.close();
    };
  }, [orderId]);

  // Ask for notification permission at a sensible moment — right when the
  // order gets confirmed, not on page load — so it's already resolved by
  // the time out_for_delivery actually needs to fire one.
  useEffect(() => {
    if (
      order?.status === "confirmed" &&
      !permissionRequestedRef.current &&
      "Notification" in window &&
      Notification.permission === "default"
    ) {
      permissionRequestedRef.current = true;
      Notification.requestPermission();
    }
  }, [order]);

  // Fire the system notification only if the tab isn't focused — if it is,
  // the on-screen banner below is enough, a duplicate notification would
  // just be noise.
  useEffect(() => {
    if (!order || order.status !== "out_for_delivery" || notifiedRef.current) return;
    notifiedRef.current = true;
    if (document.visibilityState === "visible") return;
    if (!("Notification" in window) || Notification.permission !== "granted") return;

    navigator.serviceWorker?.getRegistration().then((registration) => {
      registration?.showNotification("Out for delivery", {
        body: `Order #${order.order_number} is on its way — head to your drop-off point.`,
        tag: `order-${order.id}`,
      });
    });
  }, [order]);

  if (error) {
    return (
      <div className="px-page py-10 text-center">
        <p className="text-diversity-red mb-4">{error}</p>
        <Link to="/restaurants">
          <Button variant="secondary">Back to restaurants</Button>
        </Link>
      </div>
    );
  }

  if (!order) {
    return <p className="px-page py-10 text-center text-navy/40">Loading order…</p>;
  }

  if (order.status === "refused") {
    return (
      <div className="px-page py-10 text-center">
        <p className="text-title text-diversity-red mb-2">Order #{order.order_number} was declined</p>
        <p className="text-sm text-navy/60 mb-1">The restaurant couldn't take this order.</p>
        <p className="text-sm text-navy/60 mb-6">
          {order.refund_status === "succeeded" && `Your €${order.service_fee_amount} service fee has been refunded.`}
          {order.refund_status === "pending" && `Your €${order.service_fee_amount} service fee refund is being processed.`}
          {order.refund_status === "failed" &&
            `We couldn't process your €${order.service_fee_amount} service fee refund automatically — we're on it, and it'll be refunded shortly.`}
        </p>
        <Link to="/restaurants">
          <Button variant="primary">Place a new order</Button>
        </Link>
      </div>
    );
  }

  const dropOffLabel = order.drop_point.block_label
    ? `${order.drop_point.college_name} — Block ${order.drop_point.block_label}`
    : order.drop_point.college_name;

  return (
    <div className="px-page py-page">
      <p className="text-label text-navy/50">Order</p>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-display text-navy">#{order.order_number}</h1>
        <StatusChip status={order.status} />
      </div>

      <RouteProgress status={order.status} />

      {wsStatus === "reconnecting" && (
        <p className="text-xs text-navy/40 mb-2">Reconnecting to live updates&hellip;</p>
      )}

      {order.status === "out_for_delivery" && <OutForDeliveryBanner dropOffLabel={dropOffLabel} />}

      <Card className="mb-sm">
        <h2 className="text-label text-navy/50 mb-2">Items</h2>
        <ul className="text-sm text-navy/80 space-y-1">
          {order.items.map((item, i) => (
            <li key={i} className="flex justify-between">
              <span>
                {item.quantity}&times; {item.name}
              </span>
              <span>&euro;{(parseFloat(item.price) * item.quantity).toFixed(2)}</span>
            </li>
          ))}
        </ul>
      </Card>

      <Card className="mb-sm">
        <h2 className="text-label text-navy/50 mb-1">Delivering to</h2>
        <p className="text-sm text-navy/80">{dropOffLabel}</p>
      </Card>

      <Card>
        <p className="text-sm text-navy/70">
          Pay <span className="font-medium capitalize">{order.payment_method}</span> to the driver on arrival.
        </p>
      </Card>
    </div>
  );
}
