import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import { openTicketedSocket } from "../lib/ws";
import type { Order } from "../lib/types";
import type { LatLng } from "../lib/mapLayout";
import { formatEta, haversineDistanceMeters } from "../lib/geo";
import { ArrivalEstimate } from "../components/ArrivalEstimate";
import { useAuth } from "../context/AuthContext";
import { ensurePushSubscription } from "../lib/push";
import { useLiveActivity } from "../lib/liveActivity";
import { Button, Card, Sheet, StatusChip } from "../components/ui";
import { formatSlot } from "../lib/slotTime";
import { RouteProgress } from "../components/RouteProgress";
import { OutForDeliveryBanner } from "../components/OutForDeliveryBanner";
import { DeliveredBanner } from "../components/DeliveredBanner";
import { DriverMap } from "../components/DriverMap";
import { OrderFeedbackPanel } from "../components/OrderFeedbackPanel";

// Shared by the cancelled/expired/refused terminal screens — same honest,
// state-driven money copy in every case, just the surrounding framing
// differs (declined vs. backed-out vs. nobody-responded). Payments are
// authorized at checkout and only captured on acceptance, so for a
// current order the answer is "nothing was taken" (the hold is released);
// the refund lines only apply to older orders whose fee was charged at once.
function refundCopy(order: Order): string {
  const amount = order.online_amount ?? order.service_fee_amount;
  if (order.payment_status === "cancelled") {
    return `No money was taken — the €${amount} hold on your card has been released.`;
  }
  if (order.payment_status === "cancel_pending") return `No money was taken — we're releasing the €${amount} hold on your card.`;
  if (order.payment_status === "cancel_failed") {
    return `No money was taken. The €${amount} hold on your card will disappear on its own within a few days.`;
  }
  if (order.refund_status === "succeeded") return `Your €${order.service_fee_amount} service fee has been refunded.`;
  if (order.refund_status === "pending") return `Your €${order.service_fee_amount} service fee refund is being processed.`;
  if (order.refund_status === "failed") {
    return `We couldn't process your €${order.service_fee_amount} service fee refund automatically — we're on it, and it'll be refunded shortly.`;
  }
  return "";
}

// The "how is this paid" line on an active order.
function paymentLine(order: Order): string {
  if (order.payment_method === "online") {
    const amount = order.online_amount ? `€${order.online_amount}` : "your order";
    if (order.payment_status === "captured") return `Paid in the app (${amount}) — nothing to pay at the door.`;
    if (order.payment_status === "capture_review") {
      return "Your online payment went through late — please still pay at the door; CUB Eats will refund the online charge.";
    }
    if (order.payment_status === "capture_failed") {
      // Honest: the restaurant will ask for the food money at the door.
      return "Your online payment didn't go through, so nothing was charged — please pay for the food at the door (cash or card).";
    }
    return `Paying ${amount} in the app — your card is charged once the restaurant accepts.`;
  }
  return `Pay ${order.payment_method} to the driver on arrival.`;
}

export function OrderStatusScreen() {
  const { id } = useParams<{ id: string }>();
  // A group member (not the host/payer) arriving from the group screen —
  // the order is the host's, so only the host may cancel it (the server
  // would 404 anyone else); don't offer a button that can only fail.
  const isGroupGuest = !!(useLocation().state as { groupMember?: boolean } | null)?.groupMember;
  const orderId = Number(id);
  const { auth } = useAuth();
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [wsStatus, setWsStatus] = useState<"connecting" | "connected" | "reconnecting" | "stopped">("connecting");
  const [confirmingCancel, setConfirmingCancel] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [driverPosition, setDriverPosition] = useState<LatLng | null>(null);
  const permissionRequestedRef = useRef(false);
  useLiveActivity(order); // iOS Live Activity + widget (no-op on web/Android)

  // The order endpoint is student-authenticated now (401 without a valid
  // session → api.ts logs out; 404 if it isn't this student's order or
  // group order).
  const token = auth?.token;

  useEffect(() => {
    if (!token) return;
    let active = true;
    api
      .getOrder(token, orderId)
      .then((o) => {
        if (active) setOrder(o);
      })
      .catch(() => {
        if (active) setError("Couldn't load this order.");
      });
    return () => {
      active = false;
    };
  }, [token, orderId]);

  // No reconnect meant a dropped connection (phone locks, wifi blip) left
  // tracking silently stalled with no way to recover short of a manual
  // reload. Reconnects with capped exponential backoff and re-fetches the
  // order on each (re)connect, since a status change that arrived while
  // disconnected would otherwise never be reflected. Each attempt first
  // POSTs for a fresh single-use ticket (lib/ws.ts); 4401 / ticket 401 log
  // out, 404 / 4004 stop retrying.
  useEffect(() => {
    if (!token) return;
    return openTicketedSocket({
      token,
      fetchTicket: () => api.getOrderWsTicket(token, orderId),
      path: `/ws/orders/${orderId}/`,
      backoffMs: (attempt) => Math.min(1000 * 2 ** (attempt - 1), 15000),
      onOpen: () => {
        setWsStatus("connected");
        api.getOrder(token, orderId).then(setOrder).catch(() => {});
      },
      onMessage: (event) => {
        const msg = JSON.parse(event.data);
        if (msg.event === "order.status_changed") {
          // Also carries refund_status: refusing an order triggers an
          // auto-refund attempt right after the status itself changes (see
          // backend services.py), so a second push often follows within a
          // second or two once that attempt resolves. decline_message was a
          // real bug: it was composed and stored correctly on the backend
          // all along, but never included in this payload (or the initial
          // GET fetch) until now — see Order.decline_message's docstring.
          setOrder((prev) =>
            prev
              ? {
                  ...prev,
                  status: msg.status,
                  refund_status: msg.refund_status,
                  // Changes on its own after accept (captured) or refuse
                  // (hold released), in a second push.
                  payment_status: msg.payment_status ?? prev.payment_status,
                  decline_message: msg.decline_message,
                  ...("ready_at" in msg ? { ready_at: msg.ready_at, estimated_delivery_at: msg.estimated_delivery_at } : {}),
                }
              : prev,
          );
        } else if (msg.event === "order.eta_changed") {
          // The restaurant tapped "+10 min" / "Ready now".
          setOrder((prev) =>
            prev ? { ...prev, ready_at: msg.ready_at, estimated_delivery_at: msg.estimated_delivery_at } : prev,
          );
        } else if (msg.event === "driver.location") {
          // Backend only ever sends this while the order is genuinely
          // out_for_delivery with a driver actively sharing (see
          // apps/orders/services.update_driver_location) — no client-side
          // gating needed here beyond where the map itself renders, below.
          setDriverPosition([parseFloat(msg.lat), parseFloat(msg.lng)]);
        }
      },
      onDisconnect: () => setWsStatus("reconnecting"),
      onStop: () => setWsStatus("stopped"),
    });
  }, [token, orderId]);

  // Ask for notification permission at a sensible moment — right when the
  // order gets confirmed, not on page load — so it's already resolved by
  // the time out_for_delivery actually needs to fire one. Once granted,
  // immediately registers a real Web Push subscription too (see
  // lib/push.ts) — this is what lets out_for_delivery reach the student
  // even after they've fully closed the app; requestPermission() alone
  // doesn't subscribe anything.
  useEffect(() => {
    if (
      order?.status === "confirmed" &&
      !permissionRequestedRef.current &&
      "Notification" in window &&
      Notification.permission === "default" &&
      auth
    ) {
      permissionRequestedRef.current = true;
      Notification.requestPermission().then((permission) => {
        if (permission === "granted") ensurePushSubscription(auth.token);
      });
    }
  }, [order, auth]);

  // The on-screen banner below (rendered further down, gated on
  // order.status === "out_for_delivery") is this screen's own high-
  // attention takeover for when the tab is actually open — untouched by
  // push. The system notification for out_for_delivery used to be a local
  // showNotification() triggered from here whenever the tab was hidden;
  // that's now handled by a real server-sent push (see sw.ts's 'push'
  // handler + apps/orders/services.py's transition_order_status on the
  // backend), which covers hidden-but-open AND fully-closed alike — a
  // second local call here would just double up the same notification.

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
        {/* The restaurant's actual reason (+ the fixed "Please place a new
            order :)" append — see RefuseOrderView), falling back to the old
            generic line only if the restaurant left the reason blank. Real
            bug fixed here: this was composed and stored correctly on the
            backend all along, but genuinely never reached this screen
            before — see Order.decline_message's docstring. */}
        <p className="text-sm text-navy/60 mb-1">{order.decline_message || "The restaurant couldn't take this order."}</p>
        <p className="text-sm text-navy/60 mb-6">{refundCopy(order)}</p>
        <Link to="/restaurants">
          <Button variant="primary">Place a new order</Button>
        </Link>
      </div>
    );
  }

  if (order.status === "cancelled") {
    return (
      <div className="px-page py-10 text-center">
        <p className="text-title text-navy mb-2">Order #{order.order_number} was cancelled</p>
        <p className="text-sm text-navy/60 mb-1">You cancelled this order before the restaurant responded.</p>
        <p className="text-sm text-navy/60 mb-6">{refundCopy(order)}</p>
        <Link to="/restaurants">
          <Button variant="primary">Place a new order</Button>
        </Link>
      </div>
    );
  }

  if (order.status === "expired") {
    return (
      <div className="px-page py-10 text-center">
        <p className="text-title text-navy mb-2">Order #{order.order_number} timed out</p>
        {/* Distinct from "refused" on purpose — this wasn't a decision,
            nobody responded. A restaurant missing a busy-kitchen
            notification isn't the same as declining the order. */}
        <p className="text-sm text-navy/60 mb-1">The restaurant didn't respond in time — nobody declined your order.</p>
        <p className="text-sm text-navy/60 mb-6">{refundCopy(order)}</p>
        <Link to="/restaurants">
          <Button variant="primary">Place a new order</Button>
        </Link>
      </div>
    );
  }

  const cancelOrder = async () => {
    if (!auth) return;
    setCancelling(true);
    setCancelError(null);
    try {
      const updated = await api.cancelOrder(auth.token, orderId);
      setOrder(updated);
      setConfirmingCancel(false);
    } catch (err) {
      setCancelError(err instanceof ApiError ? err.detail : "Couldn't cancel this order. Try again.");
    } finally {
      setCancelling(false);
    }
  };

  // order.drop_point is null for a custom (geocoded, off the fixed college
  // list) drop-off — see CLAUDE.md's "Custom student location" section.
  // Falls back to the plain address/coordinates; a richer treatment (a
  // distinct pin style, etc.) is Stage 2's job, not this screen's.
  const dropOffLabel = order.drop_point
    ? order.drop_point.block_label
      ? `${order.drop_point.college_name} — Block ${order.drop_point.block_label}`
      : order.drop_point.college_name
    : (order.custom_address ?? "Custom location");
  const dropOffPosition: LatLng = order.drop_point
    ? [parseFloat(order.drop_point.lat), parseFloat(order.drop_point.lng)]
    : [parseFloat(order.custom_lat ?? "0"), parseFloat(order.custom_lng ?? "0")];
  // Recomputed every render, so it updates live as driverPosition changes
  // over the WS connection above — no separate effect/state needed. Only
  // shown once a real position has arrived (see OutForDeliveryBanner).
  const etaLabel = driverPosition ? formatEta(haversineDistanceMeters(driverPosition, dropOffPosition)) : null;

  return (
    <div className="px-page py-page">
      <p className="text-label text-navy/50">Order</p>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-display text-navy">#{order.order_number}</h1>
        <StatusChip status={order.status} />
      </div>
      {order.is_group_order && <p className="text-label text-navy/50 -mt-4 mb-4">Group order</p>}

      <RouteProgress status={order.status} />

      <ArrivalEstimate order={order} hasLiveDriverEta={!!etaLabel} />

      {wsStatus === "reconnecting" && (
        <p className="text-xs text-navy/40 mb-2">Reconnecting to live updates&hellip;</p>
      )}

      {order.status === "out_for_delivery" && <OutForDeliveryBanner dropOffLabel={dropOffLabel} etaLabel={etaLabel} />}
      {/* Only during out_for_delivery — not before (no driver yet) or
          after (delivered, nothing left to track). See CLAUDE.md's Driver
          flow Stage 4. */}
      {order.status === "out_for_delivery" && <DriverMap driverPosition={driverPosition} dropOffPosition={dropOffPosition} />}
      {order.status === "delivered" && <DeliveredBanner />}

      <Card className="mb-sm">
        <h2 className="text-label text-navy/50 mb-2">Items</h2>
        <ul className="text-sm text-navy/80 space-y-1">
          {order.items.map((item, i) => (
            <li key={i}>
              <div className="flex justify-between">
                <span>
                  {item.quantity}&times; {item.is_bundle && <span className="text-navy/50">[Bundle] </span>}
                  {item.name}
                </span>
                <span>&euro;{(parseFloat(item.price) * item.quantity).toFixed(2)}</span>
              </div>
              {/* Frozen at order time (see apps/orders/models.OrderItem's
                  bundle_items_snapshot) — stays correct even if the bundle
                  was later edited or deleted. */}
              {item.is_bundle && item.bundle_items_snapshot.length > 0 && (
                <p className="text-xs text-navy/50">{item.bundle_items_snapshot.map((c) => `${c.quantity}× ${c.name}`).join(", ")}</p>
              )}
              {item.notes && <p className="text-xs text-navy/50 italic">"{item.notes}"</p>}
            </li>
          ))}
        </ul>
        {/* Uses the order's own frozen deal_title/discount_amount — never
            recomputed live — so this stays correct even if the deal that
            applied has since been edited or expired (see
            apps/orders/models.py's snapshot fields). */}
        {parseFloat(order.discount_amount) > 0 && (
          <div className="flex justify-between text-sm text-navy/50 border-t border-navy/10 mt-2 pt-2">
            <span>{order.deal_title}</span>
            <span>&minus;&euro;{parseFloat(order.discount_amount).toFixed(2)}</span>
          </div>
        )}
      </Card>

      <Card className="mb-sm">
        <h2 className="text-label text-navy/50 mb-1">Delivering to</h2>
        <p className="text-sm text-navy/80">{dropOffLabel}</p>
        {/* Batched delivery slot (frozen at order time). The restaurant
            still accepts within the normal window; only delivery waits. */}
        {order.scheduled_for && (
          <p className="text-sm font-semibold text-navy mt-1">Scheduled for {formatSlot(order.scheduled_for)}</p>
        )}
      </Card>

      <Card className={order.status === "placed" ? "mb-sm" : ""}>
        <p className="text-sm text-navy/70">{paymentLine(order)}</p>
      </Card>

      {/* Only while placed — once the restaurant has responded, backing out
          no longer applies (see CLAUDE.md). */}
      {order.status === "placed" && !isGroupGuest && (
        <button onClick={() => setConfirmingCancel(true)} className="w-full text-center text-sm text-diversity-red font-medium py-2">
          Cancel order
        </button>
      )}

      {/* Rating + "Problem with my order" (apps/feedback) — delivered, or
          out for delivery long enough to report "never arrived". */}
      {token && (order.status === "delivered" || order.status === "out_for_delivery") && (
        <OrderFeedbackPanel token={token} orderId={order.id} orderStatus={order.status} />
      )}

      <Sheet open={confirmingCancel} onClose={() => setConfirmingCancel(false)} title="Cancel this order?">
        <p className="text-body text-navy/70 mb-4">
          The restaurant hasn't responded yet.{" "}
          {order.payment_status === "authorized"
            ? "Nothing has been charged — the hold on your card will be released."
            : `Your €${order.service_fee_amount} service fee will be refunded.`}
        </p>
        {cancelError && <p className="text-sm text-diversity-red mb-3">{cancelError}</p>}
        <div className="flex gap-2">
          <Button variant="secondary" fullWidth onClick={() => setConfirmingCancel(false)} disabled={cancelling}>
            Keep order
          </Button>
          <Button variant="primary" fullWidth onClick={cancelOrder} disabled={cancelling}>
            {cancelling ? "Cancelling…" : "Cancel order"}
          </Button>
        </div>
      </Sheet>
    </div>
  );
}
