import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, WS_BASE_URL } from "../lib/api";
import type { Order, OrderStatus } from "../lib/types";
import { useDeliveryLocation } from "../context/LocationContext";

const STEPS: { status: OrderStatus; label: string }[] = [
  { status: "placed", label: "Placed" },
  { status: "confirmed", label: "Confirmed" },
  { status: "out_for_delivery", label: "Out for delivery" },
];

export function OrderStatusScreen() {
  const { id } = useParams<{ id: string }>();
  const orderId = Number(id);
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { selected } = useDeliveryLocation();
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
      <div className="px-4 py-10 text-center">
        <p className="text-red-600 mb-4">{error}</p>
        <Link to="/restaurants" className="text-brand font-semibold">
          Back to restaurants
        </Link>
      </div>
    );
  }

  if (!order) {
    return <p className="px-4 py-10 text-center text-neutral-400">Loading order…</p>;
  }

  if (order.status === "refused") {
    return (
      <div className="px-4 py-10 text-center">
        <p className="text-lg font-bold text-neutral-900 mb-2">Order #{order.order_number} was declined</p>
        <p className="text-sm text-neutral-600 mb-6">The restaurant couldn't take this order.</p>
        <Link to="/restaurants" className="inline-block px-5 py-2.5 rounded-full bg-brand text-white font-semibold">
          Place a new order
        </Link>
      </div>
    );
  }

  const currentStepIndex = STEPS.findIndex((s) => s.status === order.status);

  return (
    <div className="px-4 py-6">
      <p className="text-sm text-neutral-500">Order</p>
      <h1 className="text-2xl font-bold text-neutral-900 mb-6">#{order.order_number}</h1>

      <div className="flex items-center mb-8">
        {STEPS.map((step, i) => (
          <div key={step.status} className="flex-1 flex items-center">
            <div className="flex flex-col items-center flex-1">
              <div
                className={`h-8 w-8 rounded-full flex items-center justify-center text-sm font-bold ${
                  i <= currentStepIndex ? "bg-brand text-white" : "bg-neutral-200 text-neutral-400"
                }`}
              >
                {i < currentStepIndex ? "✓" : i + 1}
              </div>
              <span className={`text-xs mt-1.5 text-center ${i <= currentStepIndex ? "text-neutral-900 font-medium" : "text-neutral-400"}`}>
                {step.label}
              </span>
            </div>
            {i < STEPS.length - 1 && (
              <div className={`h-0.5 flex-1 -mt-5 ${i < currentStepIndex ? "bg-brand" : "bg-neutral-200"}`} />
            )}
          </div>
        ))}
      </div>

      <section className="rounded-xl border border-neutral-200 bg-white p-4 mb-3">
        <h2 className="text-sm font-semibold text-neutral-500 mb-2">Items</h2>
        <ul className="text-sm text-neutral-700 space-y-1">
          {order.items.map((item, i) => (
            <li key={i} className="flex justify-between">
              <span>
                {item.quantity}&times; {item.name}
              </span>
              <span>&euro;{(parseFloat(item.price) * item.quantity).toFixed(2)}</span>
            </li>
          ))}
        </ul>
      </section>

      {selected && (
        <section className="rounded-xl border border-neutral-200 bg-white p-4 mb-3">
          <h2 className="text-sm font-semibold text-neutral-500 mb-1">Delivering to</h2>
          <p className="text-sm text-neutral-800">
            {selected.college.name}
            {selected.dropPoint.block_label ? ` — Block ${selected.dropPoint.block_label}` : ""}
          </p>
        </section>
      )}

      <section className="rounded-xl border border-neutral-200 bg-white p-4">
        <p className="text-sm text-neutral-600">
          Pay <span className="font-medium capitalize">{order.payment_method}</span> to the driver on arrival.
        </p>
      </section>
    </div>
  );
}
