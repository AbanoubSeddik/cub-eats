import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { useCart } from "../context/CartContext";
import { api, ApiError } from "../lib/api";
import type { MenuItem, OrderHistoryEntry } from "../lib/types";
import { Button, Card, Sheet, StatusChip } from "../components/ui";
import { RestaurantAvatar } from "../components/RestaurantAvatar";

interface ReorderPreview {
  order: OrderHistoryEntry;
  // Notes carry over on reorder — recommended and made explicit rather
  // than silently dropped or silently kept: a repeat "no onions" is far
  // more likely wanted again than not, and the alternative (silently
  // losing it) is the more surprising outcome for something this small.
  matched: { item: MenuItem; quantity: number; notes: string | null }[];
  skipped: string[];
  replacesCart: boolean;
}

const dateFormatter = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });

export function OrderHistoryScreen() {
  const { auth } = useAuth();
  const cart = useCart();
  const navigate = useNavigate();

  const [orders, setOrders] = useState<OrderHistoryEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [preparingId, setPreparingId] = useState<number | null>(null);
  const [rowError, setRowError] = useState<{ id: number; message: string } | null>(null);
  const [preview, setPreview] = useState<ReorderPreview | null>(null);

  useEffect(() => {
    if (!auth) return;
    api
      .getOrderHistory(auth.token)
      .then(setOrders)
      .catch((err) => setError(err instanceof ApiError ? err.detail : "Couldn't load your order history."));
  }, [auth]);

  // RequireAuth guarantees `auth` is set for every route this screen is
  // reachable from — this narrows the type for auth.token above/below.
  if (!auth) return null;

  const startReorder = async (order: OrderHistoryEntry) => {
    setRowError(null);
    setPreparingId(order.id);
    try {
      const menu = await api.getRestaurantMenu(order.restaurant_id);
      const availableById = new Map(menu.menu_items.filter((item) => item.is_available).map((item) => [item.id, item]));

      const matched: { item: MenuItem; quantity: number; notes: string | null }[] = [];
      const skipped: string[] = [];
      for (const line of order.items) {
        const liveItem = line.menu_item_id !== null ? availableById.get(line.menu_item_id) : undefined;
        if (liveItem) matched.push({ item: liveItem, quantity: line.quantity, notes: line.notes });
        else skipped.push(line.name);
      }

      if (matched.length === 0) {
        setRowError({ id: order.id, message: "None of these items are available anymore." });
        return;
      }

      const replacesCart = cart.lines.length > 0 && cart.restaurant?.id !== order.restaurant_id;
      setPreview({ order, matched, skipped, replacesCart });
    } catch (err) {
      setRowError({ id: order.id, message: err instanceof ApiError ? err.detail : "Couldn't check this restaurant's menu." });
    } finally {
      setPreparingId(null);
    }
  };

  const confirmReorder = () => {
    if (!preview) return;
    const restaurant = {
      id: preview.order.restaurant_id,
      name: preview.order.restaurant_name,
      image_url: preview.order.restaurant_image_url,
    };
    cart.replaceRestaurant(restaurant);
    for (const { item, quantity, notes } of preview.matched) {
      for (let i = 0; i < quantity; i++) cart.addItem(restaurant, item, notes ?? undefined);
    }
    setPreview(null);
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
                  {item.quantity}&times; {item.name}
                  {item.notes && <span className="text-navy/50 italic"> &mdash; "{item.notes}"</span>}
                </li>
              ))}
            </ul>

            {rowError?.id === order.id && <p className="text-sm text-diversity-red mb-2">{rowError.message}</p>}

            <Button
              variant="secondary"
              fullWidth
              onClick={() => startReorder(order)}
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

      <Sheet open={!!preview} onClose={() => setPreview(null)} title="Add to cart?">
        {preview && (
          <>
            {preview.replacesCart && (
              <p className="text-sm text-diversity-red mb-3">
                This replaces your current cart (items from {cart.restaurant?.name}).
              </p>
            )}
            <ul className="text-sm text-navy/80 space-y-1 mb-3">
              {preview.matched.map(({ item, quantity, notes }) => (
                <li key={item.id}>
                  <div className="flex justify-between">
                    <span>
                      {quantity}&times; {item.name}
                    </span>
                    <span>&euro;{item.price}</span>
                  </div>
                  {notes && <p className="text-xs text-navy/50 italic">"{notes}"</p>}
                </li>
              ))}
            </ul>
            {preview.skipped.length > 0 && (
              <p className="text-sm text-navy/50 mb-4">No longer available: {preview.skipped.join(", ")}</p>
            )}
            <div className="flex gap-2">
              <Button variant="secondary" fullWidth onClick={() => setPreview(null)}>
                Cancel
              </Button>
              <Button variant="primary" fullWidth onClick={confirmReorder}>
                Add to cart
              </Button>
            </div>
          </>
        )}
      </Sheet>
    </div>
  );
}
