import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, WS_BASE_URL } from "../lib/api";
import type { Order, OrderStatus } from "../lib/types";
import { Button, Card, StatusChip } from "../components/ui";

const STEPS: { status: OrderStatus; label: string }[] = [
  { status: "placed", label: "Placed" },
  { status: "confirmed", label: "Confirmed" },
  { status: "out_for_delivery", label: "Out for delivery" },
];

// Same semantic mapping as StatusChip (confirmed/out_for_delivery = green,
// placed = yellow) applied to the stepper's circles/bars. Structure is
// unchanged on purpose — this is a color swap within the existing
// 3-circle shape, not the route-fill redesign (that's a later slice).
function circleClasses(index: number, currentIndex: number, currentStatus: OrderStatus) {
  if (index < currentIndex) return "bg-healthy-green text-white";
  if (index === currentIndex) {
    return currentStatus === "placed" ? "bg-shiny-yellow text-navy" : "bg-healthy-green text-white";
  }
  return "bg-navy/10 text-navy/40";
}

export function OrderStatusScreen() {
  const { id } = useParams<{ id: string }>();
  const orderId = Number(id);
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    api
      .getOrder(orderId)
      .then(setOrder)
      .catch(() => setError("Couldn't load this order."));
  }, [orderId]);

  useEffect(() => {
    const ws = new WebSocket(`${WS_BASE_URL}/ws/orders/${orderId}/`);
    wsRef.current = ws;
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.event === "order.status_changed") {
        setOrder((prev) => (prev ? { ...prev, status: msg.status } : prev));
      }
    };
    return () => ws.close();
  }, [orderId]);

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
        <p className="text-sm text-navy/60 mb-6">The restaurant couldn't take this order.</p>
        <Link to="/restaurants">
          <Button variant="primary">Place a new order</Button>
        </Link>
      </div>
    );
  }

  const currentStepIndex = STEPS.findIndex((s) => s.status === order.status);

  return (
    <div className="px-page py-page">
      <p className="text-label text-navy/50">Order</p>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-display text-navy">#{order.order_number}</h1>
        <StatusChip status={order.status} />
      </div>

      <div className="flex items-center mb-8">
        {STEPS.map((step, i) => (
          <div key={step.status} className="flex-1 flex items-center">
            <div className="flex flex-col items-center flex-1">
              <div className={`h-8 w-8 rounded-full flex items-center justify-center text-sm font-bold ${circleClasses(i, currentStepIndex, order.status)}`}>
                {i < currentStepIndex ? "✓" : i + 1}
              </div>
              <span className={`text-xs mt-1.5 text-center ${i <= currentStepIndex ? "text-navy font-medium" : "text-navy/40"}`}>
                {step.label}
              </span>
            </div>
            {i < STEPS.length - 1 && (
              <div className={`h-0.5 flex-1 -mt-5 ${i < currentStepIndex ? "bg-healthy-green" : "bg-navy/10"}`} />
            )}
          </div>
        ))}
      </div>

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
        <p className="text-sm text-navy/80">
          {order.drop_point.college_name}
          {order.drop_point.block_label ? ` — Block ${order.drop_point.block_label}` : ""}
        </p>
      </Card>

      <Card>
        <p className="text-sm text-navy/70">
          Pay <span className="font-medium capitalize">{order.payment_method}</span> to the driver on arrival.
        </p>
      </Card>
    </div>
  );
}
