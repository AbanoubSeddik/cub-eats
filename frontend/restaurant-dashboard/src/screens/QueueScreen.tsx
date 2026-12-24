import { useEffect, useState, type DragEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import { openRestaurantSocket } from "../lib/ws";
import type { Driver, Order } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { OrderCard } from "../components/OrderCard";
import { DraggableOrderCard } from "../components/DraggableOrderCard";
import { DriverZone } from "../components/DriverZone";
import { DriversMap, type DriverPin } from "../components/DriversMap";
import { formatSlot, groupBySlot } from "../lib/slotTime";

// A driver sends a position roughly every 5s while active (see the driver
// app) — 20s (4x that) tolerates a couple of missed/delayed sends without
// the pin flickering, while still dropping a driver who's actually gone
// idle (delivered their last order, closed the app) reasonably promptly.
// Purely client-side aging since positions arrive only via WS, never REST
// — see DriversMap's own docstring for why that's deliberate.
const DRIVER_PIN_STALE_MS = 20000;

// Once an order reaches any of these it no longer belongs in any of the
// three regions below — out_for_delivery included, now that the queue is
// a 3-region pre-dispatch view rather than a flat list. This also finishes
// a fix only half-done in Stage 1: that stage added `delivered` here to
// stop a crash (see CLAUDE.md), but out_for_delivery itself was still left
// sitting on-screen, relabeled in place, from before this restructure —
// the 3-region model makes that no longer correct either. An order
// dispatched from a driver's zone (or dispatched on a second staff tab)
// should disappear from this screen entirely, the same way refused/
// cancelled/expired/delivered already do.
const REMOVE_FROM_QUEUE_STATUSES: ReadonlySet<Order["status"]> = new Set([
  "out_for_delivery",
  "delivered",
  "refused",
  "cancelled",
  "expired",
]);

export function QueueScreen() {
  const { auth, handleUnauthorized } = useAuth();
  const { t } = useTranslation();
  const [orders, setOrders] = useState<Order[]>([]);
  const [drivers, setDrivers] = useState<Driver[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const [draggedOrderId, setDraggedOrderId] = useState<number | null>(null);
  const [unassignedDragOver, setUnassignedDragOver] = useState(false);
  const [unassignError, setUnassignError] = useState<string | null>(null);
  const [driverPins, setDriverPins] = useState<Record<number, DriverPin & { updatedAt: number }>>({});

  useEffect(() => {
    if (!auth) return;
    api
      .listQueue(auth.token)
      .then(setOrders)
      .catch((err) => setError(err instanceof ApiError ? err.detail : t("queue.loadError")));
    // Drivers are managed from the Manage tab, not this screen — fetched
    // once here so the zones exist without needing a manual reload after
    // adding one. A driver added/renamed on another open tab doesn't push
    // live to this screen (unlike order assignment below); the roster
    // changes rarely enough mid-shift that this wasn't worth a second WS
    // event type for this stage.
    api.listDrivers(auth.token).then(setDrivers).catch(() => {});
  }, [auth]);

  useEffect(() => {
    if (!auth) return;
    const token = auth.token;
    // Ticketed connect + capped-backoff reconnect live in lib/ws.ts (this
    // screen previously never reconnected at all). A rotated token
    // re-runs this effect (`auth` changes), which closes this socket and
    // opens a new one with a ticket from the new token.
    const stop = openRestaurantSocket({
      token,
      onUnauthorized: handleUnauthorized,
      onOpen: (isReconnect) => {
        setConnected(true);
        // Catch up on anything missed while the socket was down.
        if (isReconnect) api.listQueue(token).then(setOrders).catch(() => {});
      },
      onDisconnect: () => setConnected(false),
      onMessage: (msg) => {
        if (msg.event === "order.new") {
          const incoming: Order = msg.order;
          setOrders((prev) => (prev.some((o) => o.id === incoming.id) ? prev : [incoming, ...prev]));
        } else if (msg.event === "order.status_changed") {
          if (REMOVE_FROM_QUEUE_STATUSES.has(msg.status)) {
            // Covers cross-tab sync too: previously only the tab whose own
            // action triggered the REST response removed the card locally —
            // a second staff tab just sat there re-labelled. Every tab's WS
            // push removes it now, needed for cancel/expire (no local
            // dashboard action to piggyback on) and for a batch dispatch
            // fired from a different tab.
            setOrders((prev) => prev.filter((o) => o.id !== msg.id));
          } else {
            // payment_status/amount_to_collect too: the capture result after
            // an accept arrives as a second status_changed (same status, new
            // payment state), so a failed capture flags the card live.
            setOrders((prev) =>
              prev.map((o) =>
                o.id === msg.id
                  ? {
                      ...o,
                      status: msg.status,
                      ...(msg.payment_status ? { payment_status: msg.payment_status } : {}),
                      ...(msg.amount_to_collect ? { amount_to_collect: msg.amount_to_collect } : {}),
                      // Accept sets ready_at (prep time); another tab's
                      // accept must show the same countdown.
                      ...("ready_at" in msg ? { ready_at: msg.ready_at, estimated_delivery_at: msg.estimated_delivery_at } : {}),
                    }
                  : o,
              ),
            );
          }
        } else if (msg.event === "order.eta_changed") {
          // "+10 min" / "Ready now" from any tab.
          setOrders((prev) =>
            prev.map((o) => (o.id === msg.id ? { ...o, ready_at: msg.ready_at, estimated_delivery_at: msg.estimated_delivery_at } : o)),
          );
        } else if (msg.event === "order.assignment_changed") {
          // Cross-tab drag/drop sync (Stage 2) — an order dragged into or
          // out of a zone on one tab visually moves the same way on every
          // other open tab, without a refresh.
          setOrders((prev) =>
            prev.map((o) => (o.id === msg.id ? { ...o, driver_id: msg.driver_id, driver_name: msg.driver_name } : o)),
          );
        } else if (msg.event === "driver.location") {
          setDriverPins((prev) => ({
            ...prev,
            [msg.driver_id]: {
              driverId: msg.driver_id,
              driverName: msg.driver_name,
              lat: parseFloat(msg.lat),
              lng: parseFloat(msg.lng),
              dropPoints: (msg.drop_points ?? []).map((d: { lat: string; lng: string }) => ({
                lat: parseFloat(d.lat),
                lng: parseFloat(d.lng),
              })),
              updatedAt: Date.now(),
            },
          }));
        }
      },
    });

    return stop;
  }, [auth, handleUnauthorized]);

  // No "driver went idle" event exists — the backend simply stops sending
  // driver.location once a driver has no active out_for_delivery order, so
  // this screen has to notice that absence itself rather than being told.
  useEffect(() => {
    const interval = setInterval(() => {
      setDriverPins((prev) => {
        const now = Date.now();
        const next: typeof prev = {};
        let changed = false;
        for (const [id, pin] of Object.entries(prev)) {
          if (now - pin.updatedAt < DRIVER_PIN_STALE_MS) {
            next[Number(id)] = pin;
          } else {
            changed = true;
          }
        }
        return changed ? next : prev;
      });
    }, 5000);
    return () => clearInterval(interval);
  }, []);

  const handleUpdated = (updated: Order) => {
    setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
  };

  const handleRemoved = (orderId: number) => {
    setOrders((prev) => prev.filter((o) => o.id !== orderId));
  };

  const handleDispatched = (dispatched: Order[]) => {
    const dispatchedIds = new Set(dispatched.map((o) => o.id));
    setOrders((prev) => prev.filter((o) => !dispatchedIds.has(o.id)));
  };

  const handleUnassignDrop = async (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setUnassignedDragOver(false);
    const orderId = Number(e.dataTransfer.getData("text/plain"));
    if (!orderId) return;
    setUnassignError(null);
    try {
      const updated = await api.unassignOrder(auth!.token, orderId);
      handleUpdated(updated);
    } catch (err) {
      setUnassignError(err instanceof ApiError ? err.detail : t("queue.unassignError"));
    }
  };

  if (!auth) return null;

  // Falsy checks (not `=== null`), not strict-null checks — a freshly
  // WS-pushed order.new payload doesn't include driver_id at all (new
  // orders are never created pre-assigned), so it's `undefined` there
  // rather than `null` until the next full fetch; both read the same way
  // here.
  const newOrders = orders.filter((o) => o.status === "placed");
  const unassignedConfirmed = orders.filter((o) => o.status === "confirmed" && !o.driver_id);
  const ordersForDriver = (driverId: number) => orders.filter((o) => o.status === "confirmed" && o.driver_id === driverId);

  // A driver deactivated mid-shift while still holding assigned orders
  // still gets a zone rendered here (their orders would otherwise become
  // invisible — not in the unassigned list since they still have a
  // driver_id, not in any zone since inactive drivers are normally
  // filtered out) — a defensive inclusion, not the common case.
  const driversToShow = drivers.filter((d) => d.is_active || orders.some((o) => o.driver_id === d.id));

  const activeDriverPins = Object.values(driverPins);

  // Slot sub-headers only appear once at least one live order is
  // scheduled — a restaurant that never sets up slots sees no change.
  const hasScheduled = orders.some((o) => o.scheduled_for);

  return (
    <>
      <p className="text-xs text-navy/40 flex items-center gap-1.5 mb-3">
        <span className={`inline-block h-1.5 w-1.5 rounded-full ${connected ? "bg-healthy-green" : "bg-navy/20"}`} />
        {connected ? t("queue.live") : t("queue.connecting")}
      </p>

      {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

      {/* Region 1 — new orders, existing accept/refuse behavior, unchanged. */}
      <section className="mb-6">
        <h2 className="text-label text-navy/50 mb-2">{t("queue.sections.newOrders")}</h2>
        {newOrders.length === 0 && !error && <p className="text-sm text-navy/35 py-4">{t("queue.empty.noNewOrders")}</p>}
        {/* Grouped by delivery slot: ASAP first, then each batched slot
            soonest-first, each under its own header — so a 19:00 batch
            reads as one unit to cook, not interleaved with ASAP orders.
            With no scheduled orders this renders exactly as before (one
            un-headed group). */}
        {groupBySlot(newOrders).map((group) => (
          <div key={group.scheduledFor ?? "asap"} className="mb-3">
            {hasScheduled && <SlotHeader scheduledFor={group.scheduledFor} count={group.orders.length} />}
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {group.orders.map((order) => (
                <OrderCard key={order.id} order={order} onUpdated={handleUpdated} onRemoved={handleRemoved} />
              ))}
            </div>
          </div>
        ))}
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Region 2 — accepted, awaiting a driver. Also the drop target for
            dragging a card back out of a driver's zone before dispatch. */}
        <section>
          <h2 className="text-label text-navy/50 mb-2">{t("queue.sections.awaitingDriver")}</h2>
          <div
            onDragEnter={() => setUnassignedDragOver(true)}
            onDragOver={(e) => e.preventDefault()}
            onDragLeave={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget as Node)) setUnassignedDragOver(false);
            }}
            onDrop={handleUnassignDrop}
            className={`rounded-card border-2 border-dashed p-3 min-h-[6rem] transition-colors duration-150 ${
              unassignedDragOver ? "border-mobility-blue bg-mobility-blue/5" : "border-navy/20"
            }`}
          >
            {unassignError && <p className="text-sm text-diversity-red mb-2">{unassignError}</p>}
            {unassignedConfirmed.length === 0 ? (
              <p className="text-sm text-navy/35 py-4 text-center">{t("queue.empty.nothingWaitingOnDriver")}</p>
            ) : (
              groupBySlot(unassignedConfirmed).map((group) => (
                <div key={group.scheduledFor ?? "asap"} className="mb-3 last:mb-0">
                  {hasScheduled && <SlotHeader scheduledFor={group.scheduledFor} count={group.orders.length} />}
                  <div className="grid gap-3 sm:grid-cols-1 xl:grid-cols-2">
                    {group.orders.map((order) => (
                      <DraggableOrderCard
                        key={order.id}
                        order={order}
                        isDragging={draggedOrderId === order.id}
                        onDragStart={() => setDraggedOrderId(order.id)}
                        onDragEnd={() => setDraggedOrderId(null)}
                        onUpdated={handleUpdated}
                        onRemoved={handleRemoved}
                      />
                    ))}
                  </div>
                </div>
              ))
            )}
          </div>
        </section>

        {/* Region 3 — one dotted zone per active driver (plus any
            deactivated driver still holding orders, see driversToShow). */}
        <section>
          <h2 className="text-label text-navy/50 mb-2">{t("queue.sections.drivers")}</h2>
          {driversToShow.length === 0 ? (
            <p className="text-sm text-navy/35 py-4">{t("queue.empty.noDrivers")}</p>
          ) : (
            <div className="space-y-3">
              {driversToShow.map((driver) => (
                <DriverZone
                  key={driver.id}
                  token={auth.token}
                  driver={driver}
                  orders={ordersForDriver(driver.id)}
                  draggedOrderId={draggedOrderId}
                  onOrderDragStart={setDraggedOrderId}
                  onOrderDragEnd={() => setDraggedOrderId(null)}
                  onOrderUpdated={handleUpdated}
                  onOrderRemoved={handleRemoved}
                  onDispatched={handleDispatched}
                />
              ))}
            </div>
          )}
        </section>
      </div>

      {/* Live drivers map — a new standalone section rather than folded
          into the driver-zones area above: those zones are already dense
          (drag targets, dispatch buttons, order cards) and are about
          pre-dispatch staging, a fundamentally different concern from "where
          is everyone right now" situational awareness once orders are
          already out. Placed last since it's a summary view, not part of
          the drag-and-drop workflow above it. */}
      <section className="mt-6">
        <h2 className="text-label text-navy/50 mb-2">{t("queue.sections.liveDrivers")}</h2>
        {activeDriverPins.length === 0 ? (
          <p className="text-sm text-navy/35 py-4">{t("queue.empty.noDriversSharing")}</p>
        ) : (
          <DriversMap pins={activeDriverPins} />
        )}
      </section>
    </>
  );
}

function SlotHeader({ scheduledFor, count }: { scheduledFor: string | null; count: number }) {
  const { t } = useTranslation();
  return (
    <p className="text-sm font-semibold text-navy mb-1.5">
      {scheduledFor ? formatSlot(scheduledFor, t) : t("schedule.asap")}
      <span className="font-normal text-navy/50"> · {t("schedule.ordersInSlot", { count })}</span>
    </p>
  );
}
