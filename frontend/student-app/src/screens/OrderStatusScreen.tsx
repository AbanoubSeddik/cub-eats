import { useEffect, useRef, useState, type ReactNode } from "react";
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
import { Button, Card, Sheet, Skeleton } from "../components/ui";
import { EmptyState } from "../components/EmptyState";
import { IconPin } from "../components/icons";
import { haptic } from "../lib/haptics";
import { formatSlot } from "../lib/slotTime";
import { RouteProgress } from "../components/RouteProgress";
import { OutForDeliveryBanner } from "../components/OutForDeliveryBanner";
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

  // A short haptic tick whenever a live update moves the order along
  // (not on the first load).
  const lastStatusRef = useRef<string | null>(null);
  useEffect(() => {
    if (!order) return;
    if (lastStatusRef.current && lastStatusRef.current !== order.status) {
      haptic(["refused", "cancelled", "expired"].includes(order.status) ? "warning" : "success");
    }
    lastStatusRef.current = order.status;
  }, [order]);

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
      <div className="px-page pt-6">
        <EmptyState
          art="ticket"
          title="Couldn't load this order"
          body={error}
          action={
            <Link
              to="/history"
              className="pressable inline-flex min-h-12 items-center rounded-full bg-surface px-6 font-semibold text-ink shadow-card"
            >
              See your orders
            </Link>
          }
        />
      </div>
    );
  }

  if (!order) {
    return (
      <div className="px-page pt-2 space-y-4" aria-busy="true" aria-label="Loading order">
        <Skeleton className="h-56 rounded-card" />
        <Skeleton className="h-28 rounded-card" />
        <Skeleton className="h-16 rounded-card" />
      </div>
    );
  }

  if (order.status === "refused") {
    return (
      <VoidTicket order={order} stamp="Declined" title="The restaurant declined this order">
        {/* The restaurant's actual reason (+ the fixed "Please place a new
            order :)" append — see RefuseOrderView), falling back to a
            generic line only if the restaurant left the reason blank. */}
        <p className="text-sm text-ink/70">{order.decline_message || "The restaurant couldn't take this order."}</p>
        <p className="mt-1 text-sm text-ink/60">{refundCopy(order)}</p>
      </VoidTicket>
    );
  }

  if (order.status === "cancelled") {
    return (
      <VoidTicket order={order} stamp="Cancelled" title="You cancelled this order">
        <p className="text-sm text-ink/70">You cancelled before the restaurant responded.</p>
        <p className="mt-1 text-sm text-ink/60">{refundCopy(order)}</p>
      </VoidTicket>
    );
  }

  if (order.status === "expired") {
    return (
      <VoidTicket order={order} stamp="Timed out" title="The restaurant didn't respond in time">
        {/* Distinct from "refused" on purpose — nobody declined it. */}
        <p className="text-sm text-ink/70">Nobody declined your order — the kitchen just never picked it up.</p>
        <p className="mt-1 text-sm text-ink/60">{refundCopy(order)}</p>
      </VoidTicket>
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
    <div className="px-page pt-2 pb-10">
      {/* The kitchen ticket: order number, a stamped headline for the
          current state, and the route filling in underneath. */}
      <section className="rounded-card bg-ticket text-on-ticket shadow-lift overflow-hidden" aria-live="polite">
        <div className="px-5 pt-5 pb-4">
          <div className="flex items-center justify-between gap-3">
            <p className="text-label text-on-ticket/60">
              {order.is_group_order ? "Group order" : "Order"}
            </p>
            <LiveDot status={wsStatus} />
          </div>
          <p className="text-display mt-0.5">#{order.order_number}</p>
          <div className="mt-4 flex items-end justify-between gap-3">
            <div className="min-w-0">
              <p key={order.status} className="text-title animate-rise">
                {HEADLINES[order.status] ?? ""}
              </p>
              <p className="text-sm text-on-ticket/65">{SUBLINES[order.status] ?? ""}</p>
            </div>
            <span
              key={`stamp-${order.status}`}
              className="shrink-0 rounded-tile bg-sticker text-on-sticker px-2.5 py-1 text-xs font-black uppercase tracking-[0.06em] animate-stamp"
            >
              {STAMPS[order.status] ?? order.status}
            </span>
          </div>
        </div>
        <div className="perforated h-3.5 bg-ticket relative">
          <div className="absolute inset-x-4 top-1/2 border-t-2 border-dashed border-on-ticket/15" />
        </div>
        <div className="px-5 pt-3 pb-5 space-y-4">
          <RouteProgress status={order.status} />
          <ArrivalEstimate order={order} hasLiveDriverEta={!!etaLabel} />
        </div>
      </section>

      {wsStatus === "reconnecting" && <p className="mt-2 text-xs text-ink/50">Reconnecting to live updates&hellip;</p>}

      <div className="mt-4">
        {order.status === "out_for_delivery" && <OutForDeliveryBanner dropOffLabel={dropOffLabel} etaLabel={etaLabel} />}
        {/* Only during out_for_delivery — not before (no driver yet) or
            after (delivered, nothing left to track). */}
        {order.status === "out_for_delivery" && <DriverMap driverPosition={driverPosition} dropOffPosition={dropOffPosition} />}
      </div>

      <Card className="mb-sm">
        <h2 className="text-label text-ink/55 mb-2">Your order</h2>
        <ul className="text-sm text-ink/85 space-y-2">
          {order.items.map((item, i) => (
            <li key={i}>
              <div className="flex justify-between gap-3">
                <span>
                  <span className="font-semibold tabular-nums">{item.quantity}&times;</span> {item.name}
                  {item.is_bundle && <span className="ms-1.5 text-xs font-semibold text-signal-ink">Combo</span>}
                </span>
                <span className="tabular-nums">&euro;{(parseFloat(item.price) * item.quantity).toFixed(2)}</span>
              </div>
              {/* Frozen at order time (bundle_items_snapshot) — stays correct
                  even if the bundle was later edited or deleted. */}
              {item.is_bundle && item.bundle_items_snapshot.length > 0 && (
                <p className="text-xs text-ink/55">{item.bundle_items_snapshot.map((c) => `${c.quantity}× ${c.name}`).join(", ")}</p>
              )}
              {item.notes && <p className="text-xs text-ink/55 italic">&ldquo;{item.notes}&rdquo;</p>}
            </li>
          ))}
        </ul>
        {/* The order's own frozen deal_title/discount_amount — never
            recomputed live. */}
        {parseFloat(order.discount_amount) > 0 && (
          <div className="flex justify-between text-sm border-t border-dashed border-ink/12 mt-3 pt-3">
            <span className="inline-flex items-center rounded-full bg-sticker text-on-sticker px-2.5 py-0.5 text-xs font-bold">{order.deal_title}</span>
            <span className="text-ok tabular-nums">&minus;&euro;{parseFloat(order.discount_amount).toFixed(2)}</span>
          </div>
        )}
      </Card>

      <Card className="mb-sm">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 h-9 w-9 shrink-0 rounded-full bg-sunken text-ink flex items-center justify-center" aria-hidden="true">
            <IconPin size={18} />
          </span>
          <div className="min-w-0">
            <h2 className="text-label text-ink/55">Delivering to</h2>
            <p className="font-semibold text-ink">{dropOffLabel}</p>
            {/* Batched delivery slot (frozen at order time). */}
            {order.scheduled_for && <p className="text-sm font-semibold text-signal-ink mt-0.5">Scheduled for {formatSlot(order.scheduled_for)}</p>}
            <p className="mt-2 text-sm text-ink/65">{paymentLine(order)}</p>
          </div>
        </div>
      </Card>

      {/* Only while placed — once the restaurant has responded, backing out
          no longer applies (see CLAUDE.md). */}
      {order.status === "placed" && !isGroupGuest && (
        <button onClick={() => setConfirmingCancel(true)} className="w-full min-h-12 text-center text-sm text-bad font-semibold">
          Cancel order
        </button>
      )}

      {/* Rating + "Problem with my order" (apps/feedback) — delivered, or
          out for delivery long enough to report "never arrived". */}
      {token && (order.status === "delivered" || order.status === "out_for_delivery") && (
        <OrderFeedbackPanel token={token} orderId={order.id} orderStatus={order.status} />
      )}

      <Sheet open={confirmingCancel} onClose={() => setConfirmingCancel(false)} title="Cancel this order?">
        <p className="text-body text-ink/70 mb-4">
          The restaurant hasn't responded yet.{" "}
          {order.payment_status === "authorized"
            ? "Nothing has been charged — the hold on your card will be released."
            : `Your €${order.service_fee_amount} service fee will be refunded.`}
        </p>
        {cancelError && <p className="text-sm text-bad mb-3">{cancelError}</p>}
        <div className="flex gap-2">
          <Button variant="secondary" fullWidth onClick={() => setConfirmingCancel(false)} disabled={cancelling}>
            Keep order
          </Button>
          <Button variant="danger" fullWidth onClick={cancelOrder} disabled={cancelling}>
            {cancelling ? "Cancelling…" : "Cancel order"}
          </Button>
        </div>
      </Sheet>
    </div>
  );
}

const STAMPS: Partial<Record<Order["status"], string>> = {
  placed: "Sent",
  confirmed: "Accepted",
  out_for_delivery: "En route",
  delivered: "Done",
};

const HEADLINES: Partial<Record<Order["status"], string>> = {
  placed: "Sent to the kitchen",
  confirmed: "Cooking now",
  out_for_delivery: "On its way to you",
  delivered: "Delivered. Enjoy!",
};

const SUBLINES: Partial<Record<Order["status"], string>> = {
  placed: "Waiting for the restaurant to accept.",
  confirmed: "The restaurant accepted your order.",
  out_for_delivery: "Get ready to head down.",
  delivered: "Thanks for ordering on CUB Eats.",
};

function LiveDot({ status }: { status: "connecting" | "connected" | "reconnecting" | "stopped" }) {
  const live = status === "connected";
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-on-ticket/70">
      <span className={`h-2 w-2 rounded-full ${live ? "bg-sticker text-sticker animate-live" : "bg-on-ticket/30"}`} aria-hidden="true" />
      {live ? "Live" : status === "stopped" ? "Not live" : "Connecting"}
    </span>
  );
}

/** Refused / cancelled / expired: the ticket, voided with a stamp, plus
 * the honest money copy and a way back in. */
function VoidTicket({ order, stamp, title, children }: { order: Order; stamp: string; title: string; children: ReactNode }) {
  return (
    <div className="px-page pt-2 pb-10">
      <section className="relative rounded-card bg-surface shadow-card overflow-hidden">
        <div className="bg-ticket text-on-ticket px-5 pt-5 pb-6">
          <p className="text-label text-on-ticket/60">Order</p>
          <p className="text-display mt-0.5 line-through decoration-bad decoration-[3px]">#{order.order_number}</p>
        </div>
        <span className="absolute top-6 end-5 rounded-tile border-[3px] border-bad px-3 py-1 text-lg font-black uppercase tracking-[0.04em] text-bad bg-surface animate-stamp">
          {stamp}
        </span>
        <div className="px-5 py-5">
          <p className="text-headline text-ink mb-1.5">{title}</p>
          {children}
        </div>
      </section>
      <div className="mt-5">
        <Link
          to="/restaurants"
          className="pressable flex min-h-14 w-full items-center justify-center rounded-full bg-signal text-on-signal text-[1.0625rem] font-semibold shadow-signal"
        >
          Place a new order
        </Link>
      </div>
    </div>
  );
}
