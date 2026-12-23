import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { api, ApiError } from "../lib/api";
import type { OrderHistoryEntry } from "../lib/types";
import { Button, Card, StatusChip } from "../components/ui";
import { RestaurantAvatar } from "../components/RestaurantAvatar";
import { ReorderPreviewSheet } from "../components/ReorderPreviewSheet";
import { useReorder, type ReorderTarget } from "../hooks/useReorder";
import { HistoryFeedbackLine } from "../components/HistoryFeedbackLine";
import type { MyFeedbackIndex } from "../lib/feedback";

const dateFormatter = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });

function toReorderTarget(order: OrderHistoryEntry): ReorderTarget {
  return {
    restaurantId: order.restaurant_id,
    restaurantName: order.restaurant_name,
    restaurantImageUrl: order.restaurant_image_url,
    items: order.items.map((line) => ({
      menuItemId: line.menu_item_id,
      name: line.name,
      quantity: line.quantity,
      notes: line.notes,
    })),
  };
}

export function OrderHistoryScreen() {
  const { auth } = useAuth();
  const navigate = useNavigate();
  const { preview, startReorder, confirmReorder, cancelReorder } = useReorder();

  const [orders, setOrders] = useState<OrderHistoryEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [preparingId, setPreparingId] = useState<number | null>(null);
  const [rowError, setRowError] = useState<{ id: number; message: string } | null>(null);
  const [feedback, setFeedback] = useState<MyFeedbackIndex>({});

  useEffect(() => {
    if (!auth) return;
    api
      .getOrderHistory(auth.token)
      .then(setOrders)
      .catch((err) => setError(err instanceof ApiError ? err.detail : "Couldn't load your order history."));
    // Best-effort: the list still works without rating/report state.
    api.getMyFeedback(auth.token).then(setFeedback).catch(() => {});
  }, [auth]);

  // RequireAuth guarantees `auth` is set for every route this screen is
  // reachable from — this narrows the type for auth.token above/below.
  if (!auth) return null;

  const handleReorder = async (order: OrderHistoryEntry) => {
    setRowError(null);
    setPreparingId(order.id);
    const result = await startReorder(toReorderTarget(order));
    if (!result.ok) setRowError({ id: order.id, message: result.message });
    setPreparingId(null);
  };

  const handleConfirm = () => {
    confirmReorder();
    navigate("/cart");
  };

  return (
    <div className="px-page py-page pb-8">
      <h1 className="text-title text-navy mb-4">Your orders</h1>

      {error && <p className="text-sm text-diversity-red">{error}</p>}
      {!orders && !error && <p className="text-sm text-navy/40 py-6 text-center">Loading your orders…</p>}
      {orders?.length === 0 && <p className="text-sm text-navy/50 py-6 text-center">No past orders yet.</p>}

      <div className="space-y-sm">
        {orders?.map((order) => (
          <Card key={order.id}>
            <div className="flex items-center gap-3 mb-2">
              <RestaurantAvatar name={order.restaurant_name} imageUrl={order.restaurant_image_url} size={44} />
              <div className="flex-1 min-w-0">
                <p className="font-medium text-navy truncate">{order.restaurant_name}</p>
                <p className="text-sm text-navy/50">
                  #{order.order_number} &middot; {dateFormatter.format(new Date(order.placed_at))}
                </p>
              </div>
              <StatusChip status={order.status} />
            </div>

            <ul className="text-sm text-navy/70 space-y-0.5 mb-3">
              {order.items.map((item, i) => (
                <li key={i}>
                  {item.quantity}&times; {item.is_bundle && <span className="text-navy/50">[Bundle] </span>}
                  {item.name}
                  {item.notes && <span className="text-navy/50 italic"> &mdash; "{item.notes}"</span>}
                  {/* Frozen at order time — stays itself, not flattened into
                      its constituents, even if the bundle was later edited
                      or deleted (see apps/orders/models.OrderItem's
                      bundle_items_snapshot). Reorder currently skips bundle
                      lines (see useReorder.ts) — same "no longer available"
                      treatment as a since-deleted menu item, flagged as a
                      deliberate scope cutoff, not an oversight. */}
                  {item.is_bundle && item.bundle_items_snapshot.length > 0 && (
                    <span className="block text-xs text-navy/50">
                      {item.bundle_items_snapshot.map((c) => `${c.quantity}× ${c.name}`).join(", ")}
                    </span>
                  )}
                </li>
              ))}
            </ul>

            <HistoryFeedbackLine
              token={auth.token}
              orderId={order.id}
              status={order.status}
              placedAt={order.placed_at}
              entry={feedback[String(order.id)]}
              onRated={(value) =>
                setFeedback((prev) => ({
                  ...prev,
                  [String(order.id)]: { report: prev[String(order.id)]?.report ?? null, rating: { value, tags: [] } },
                }))
              }
            />

            {rowError?.id === order.id && <p className="text-sm text-diversity-red mb-2">{rowError.message}</p>}

            <Button
              variant="secondary"
              fullWidth
              onClick={() => handleReorder(order)}
              disabled={preparingId === order.id || !order.restaurant_is_active}
            >
              {!order.restaurant_is_active
                ? "Restaurant unavailable"
                : preparingId === order.id
                  ? "Checking menu…"
                  : "Reorder"}
            </Button>
          </Card>
        ))}
      </div>

      <ReorderPreviewSheet preview={preview} onCancel={cancelReorder} onConfirm={handleConfirm} />
    </div>
  );
}
