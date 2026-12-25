import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { api, ApiError } from "../lib/api";
import type { OrderHistoryEntry, OrderStatus } from "../lib/types";
import { Button, Skeleton, StatusChip } from "../components/ui";
import { EmptyState } from "../components/EmptyState";
import { IconRepeat } from "../components/icons";
import { RestaurantAvatar } from "../components/RestaurantAvatar";
import { ReorderPreviewSheet } from "../components/ReorderPreviewSheet";
import { useReorder, type ReorderTarget } from "../hooks/useReorder";
import { HistoryFeedbackLine } from "../components/HistoryFeedbackLine";
import type { MyFeedbackIndex } from "../lib/feedback";

const ACTIVE: OrderStatus[] = ["placed", "confirmed", "out_for_delivery"];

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
  // Paginated endpoint: next page number to fetch, or null when exhausted.
  const [nextPage, setNextPage] = useState<number | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null);
  const [preparingId, setPreparingId] = useState<number | null>(null);
  const [rowError, setRowError] = useState<{ id: number; message: string } | null>(null);
  const [feedback, setFeedback] = useState<MyFeedbackIndex>({});

  useEffect(() => {
    if (!auth) return;
    api
      .getOrderHistory(auth.token, 1)
      .then((page) => {
        setOrders(page.results);
        setNextPage(page.next ? 2 : null);
      })
      .catch((err) => setError(err instanceof ApiError ? err.detail : "Couldn't load your order history."));
    // Best-effort: the list still works without rating/report state.
    api.getMyFeedback(auth.token).then(setFeedback).catch(() => {});
  }, [auth]);

  const loadMore = async () => {
    if (!auth || nextPage === null || loadingMore) return;
    setLoadingMore(true);
    setLoadMoreError(null);
    try {
      const page = await api.getOrderHistory(auth.token, nextPage);
      // De-dupe by id: an order placed meanwhile shifts every page by one.
      setOrders((prev) => {
        const seen = new Set((prev ?? []).map((o) => o.id));
        return [...(prev ?? []), ...page.results.filter((o) => !seen.has(o.id))];
      });
      setNextPage(page.next ? nextPage + 1 : null);
    } catch (err) {
      setLoadMoreError(err instanceof ApiError ? err.detail : "Couldn't load more orders.");
    } finally {
      setLoadingMore(false);
    }
  };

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

  const active = orders?.filter((o) => ACTIVE.includes(o.status)) ?? [];
  const past = orders?.filter((o) => !ACTIVE.includes(o.status)) ?? [];

  const renderOrder = (order: OrderHistoryEntry, live: boolean) => (
    <article key={order.id} className={`rounded-card p-4 ${live ? "bg-ticket text-on-ticket shadow-lift" : "bg-surface shadow-card"}`}>
      <Link to={`/orders/${order.id}`} className="flex items-center gap-3 mb-3">
        <RestaurantAvatar name={order.restaurant_name} imageUrl={order.restaurant_image_url} size={44} />
        <div className="flex-1 min-w-0">
          <p className={`font-semibold truncate ${live ? "" : "text-ink"}`}>{order.restaurant_name}</p>
          <p className={`text-sm tabular-nums ${live ? "text-on-ticket/60" : "text-ink/55"}`}>
            #{order.order_number}, {dateFormatter.format(new Date(order.placed_at))}
          </p>
        </div>
        {live ? (
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold">
            <span className="h-2 w-2 rounded-full bg-sticker text-sticker animate-live" aria-hidden="true" />
            Live
          </span>
        ) : (
          <StatusChip status={order.status} />
        )}
      </Link>

      <ul className={`text-sm space-y-0.5 mb-3 ${live ? "text-on-ticket/80" : "text-ink/75"}`}>
        {order.items.map((item, i) => (
          <li key={i}>
            <span className="font-semibold tabular-nums">{item.quantity}&times;</span> {item.name}
            {item.is_bundle && <span className={`ms-1.5 text-xs font-semibold ${live ? "text-sticker" : "text-signal-ink"}`}>Combo</span>}
            {item.notes && <span className="opacity-70 italic"> &ldquo;{item.notes}&rdquo;</span>}
            {/* Frozen at order time — stays itself, not flattened into its
                constituents. Reorder skips bundle lines (see useReorder.ts),
                a deliberate scope cutoff. */}
            {item.is_bundle && item.bundle_items_snapshot.length > 0 && (
              <span className="block text-xs opacity-70">{item.bundle_items_snapshot.map((c) => `${c.quantity}× ${c.name}`).join(", ")}</span>
            )}
          </li>
        ))}
      </ul>

      {live ? (
        <Link
          to={`/orders/${order.id}`}
          className="pressable flex min-h-12 w-full items-center justify-center rounded-full bg-signal text-on-signal font-semibold shadow-signal"
        >
          Track order
        </Link>
      ) : (
        <>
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

          {rowError?.id === order.id && <p className="text-sm text-bad mb-2">{rowError.message}</p>}

          <Button
            variant="secondary"
            fullWidth
            onClick={() => handleReorder(order)}
            disabled={preparingId === order.id || !order.restaurant_is_active}
          >
            <IconRepeat size={18} />
            {!order.restaurant_is_active ? "Restaurant unavailable" : preparingId === order.id ? "Checking menu…" : "Reorder"}
          </Button>
        </>
      )}
    </article>
  );

  return (
    <div className="px-page pt-2 pb-8">
      <h1 className="text-title text-ink mb-4">Your orders</h1>

      {error && <p className="text-sm text-bad">{error}</p>}
      {!orders && !error && (
        <div className="space-y-3" aria-busy="true" aria-label="Loading your orders">
          <Skeleton className="h-40 rounded-card" />
          <Skeleton className="h-40 rounded-card" />
        </div>
      )}
      {orders?.length === 0 && (
        <EmptyState
          art="ticket"
          title="No orders yet"
          body="Your orders and receipts will live here. Reorder your favourites in one tap."
          action={
            <Button variant="primary" onClick={() => navigate("/restaurants")}>
              Find something to eat
            </Button>
          }
        />
      )}

      {active.length > 0 && (
        <section className="mb-6">
          <h2 className="text-label text-ink/55 mb-2">In progress</h2>
          <div className="space-y-3">{active.map((o) => renderOrder(o, true))}</div>
        </section>
      )}

      {past.length > 0 && (
        <section>
          {active.length > 0 && <h2 className="text-label text-ink/55 mb-2">Past orders</h2>}
          <div className="space-y-3">{past.map((o) => renderOrder(o, false))}</div>
        </section>
      )}

      {nextPage !== null && (
        <div className="mt-4">
          {loadMoreError && <p className="text-sm text-bad mb-2">{loadMoreError}</p>}
          <Button variant="secondary" fullWidth onClick={loadMore} disabled={loadingMore}>
            {loadingMore ? "Loading…" : "Show older orders"}
          </Button>
        </div>
      )}

      <ReorderPreviewSheet preview={preview} onCancel={cancelReorder} onConfirm={handleConfirm} />
    </div>
  );
}
