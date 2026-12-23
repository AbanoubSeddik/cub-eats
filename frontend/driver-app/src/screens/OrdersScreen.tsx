import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../lib/api";
import { ticketedDriverSocketUrl, WS_CLOSE_FORBIDDEN, WS_CLOSE_REVOKED } from "../lib/ws";
import type { Order } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { OrderCard } from "../components/OrderCard";
import { UpcomingPickups } from "../components/UpcomingPickups";
import { Button, Card } from "../components/ui";

// Decoupled from watchPosition's own callback frequency, which varies by
// device/browser (high-accuracy GPS can fire much more often than this) —
// a fixed send interval balances live-feeling movement at campus walking/
// biking distances against battery and data usage. 5s is short enough that
// a student's map still feels "live" over a delivery that only ever covers
// a few hundred metres (see CLAUDE.md's "Short Walk" framing), and long
// enough that it doesn't meaningfully add to battery/data cost the way a
// 1s interval would for no real perceptible benefit at these distances.
const LOCATION_SEND_INTERVAL_MS = 5000;

interface CollegeGroup {
  collegeId: number;
  collegeName: string;
  collegeColor: string;
  orders: Order[];
}

// Sentinel bucket for orders with a custom (geocoded, off the fixed
// college list) drop-off — see CLAUDE.md's "Custom student location"
// section. No real college id could ever collide with this. A proper
// college-equivalent treatment for custom locations (its own color/sort
// logic) is Stage 2's job — this is only the non-crashing fallback.
const CUSTOM_LOCATION_GROUP_ID = -1;

function groupByCollege(orders: Order[]): CollegeGroup[] {
  const groups = new Map<number, CollegeGroup>();
  for (const order of orders) {
    const dp = order.drop_point;
    const groupId = dp ? dp.college_id : CUSTOM_LOCATION_GROUP_ID;
    let group = groups.get(groupId);
    if (!group) {
      group = dp
        ? { collegeId: dp.college_id, collegeName: dp.college_name, collegeColor: dp.college_primary_color, orders: [] }
        : { collegeId: CUSTOM_LOCATION_GROUP_ID, collegeName: "Custom locations", collegeColor: "#00204d", orders: [] };
      groups.set(groupId, group);
    }
    group.orders.push(order);
  }
  const result = Array.from(groups.values());
  // Sorted by block within a college — nulls (single-point colleges, and
  // every custom-location order) first, since there's nothing to sort them
  // against.
  for (const group of result) {
    group.orders.sort((a, b) => (a.drop_point?.block_label ?? "").localeCompare(b.drop_point?.block_label ?? ""));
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
  // Bumped to refetch "Coming up" (UpcomingPickups) on relevant WS events.
  const [upcomingVersion, setUpcomingVersion] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const [sharingLocation, setSharingLocation] = useState(false);
  const [showLocationPrompt, setShowLocationPrompt] = useState(false);
  const [locationError, setLocationError] = useState<string | null>(null);
  const watchIdRef = useRef<number | null>(null);
  const sendIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const lastPositionRef = useRef<{ lat: number; lng: number } | null>(null);
  // Once the driver has explicitly said no (denied, or geolocation simply
  // isn't available), don't keep re-prompting every time hasActiveOrders
  // flips — that would be nagging, not "at a sensible moment."
  const promptSuppressedRef = useRef(false);

  useEffect(() => {
    if (!auth) return;
    api
      .listMyOrders(auth.token)
      .then(setOrders)
      .catch((err) => setError(err instanceof ApiError ? err.detail : "Couldn't load your orders."));
  }, [auth]);

  // Live updates. Every connect attempt — the first one and every
  // reconnect — fetches a fresh single-use ticket first (tickets are valid
  // 60s and can't be reused). Reconnects back off exponentially (1s → 30s
  // cap) and reset once a socket actually opens. `cancelled` guards every
  // async step so an unmount (or StrictMode's dev double-mount) while a
  // ticket fetch or backoff timer is pending never opens an orphan socket.
  useEffect(() => {
    if (!auth) return;
    let cancelled = false;
    let ws: WebSocket | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;

    const scheduleReconnect = () => {
      if (cancelled) return;
      const delay = Math.min(30_000, 1000 * 2 ** attempt);
      attempt += 1;
      retryTimer = setTimeout(connect, delay);
    };

    const connect = async () => {
      retryTimer = null;
      let url: string;
      try {
        url = await ticketedDriverSocketUrl(auth.token);
      } catch (err) {
        if (cancelled) return;
        // 401: token revoked — lib/api.ts's unauthorized handler has already
        // logged out. 403/404: not allowed — retrying won't help.
        if (err instanceof ApiError && [401, 403, 404].includes(err.status)) return;
        scheduleReconnect(); // network/5xx: try again with a fresh ticket
        return;
      }
      if (cancelled) return;

      const socket = new WebSocket(url);
      ws = socket;
      socket.onopen = () => {
        attempt = 0;
        setConnected(true);
        setUpcomingVersion((v) => v + 1); // catch up after a reconnect
      };
      socket.onclose = (event) => {
        if (ws === socket) ws = null;
        if (cancelled) return;
        setConnected(false);
        if (event.code === WS_CLOSE_REVOKED) {
          // Link regenerated / driver deactivated or deleted.
          logout("revoked");
          return;
        }
        if (event.code === WS_CLOSE_FORBIDDEN) return;
        // Includes 1006 (handshake rejected / network drop): reconnect with
        // a fresh ticket — the ticket fetch will 401 if access is gone.
        scheduleReconnect();
      };
      socket.onmessage = (event) => {
        const msg = JSON.parse(event.data);
        if (msg.event === "order.upcoming_changed") {
          // Assigned/unassigned or the kitchen moved its ready time.
          setUpcomingVersion((v) => v + 1);
          return;
        }
        if (msg.event === "order.updated") {
          // A dispatch also takes the order out of "Coming up".
          setUpcomingVersion((v) => v + 1);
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
    };

    connect();

    return () => {
      cancelled = true;
      if (retryTimer !== null) clearTimeout(retryTimer);
      ws?.close();
      ws = null;
      setConnected(false);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auth]);

  const hasActiveOrders = orders.length > 0;

  const stopSharingLocation = () => {
    if (watchIdRef.current !== null) {
      navigator.geolocation.clearWatch(watchIdRef.current);
      watchIdRef.current = null;
    }
    if (sendIntervalRef.current !== null) {
      clearInterval(sendIntervalRef.current);
      sendIntervalRef.current = null;
    }
    lastPositionRef.current = null;
    setSharingLocation(false);
  };

  const startSharingLocation = () => {
    setShowLocationPrompt(false);
    if (!("geolocation" in navigator)) {
      promptSuppressedRef.current = true;
      setLocationError("This browser can't share your location.");
      return;
    }
    watchIdRef.current = navigator.geolocation.watchPosition(
      (position) => {
        lastPositionRef.current = { lat: position.coords.latitude, lng: position.coords.longitude };
      },
      () => {
        // Covers both a denial and a runtime failure (signal lost, etc.) —
        // either way, stop trying and tell the driver plainly; nothing
        // else in the app depends on this, so it's not a blocking error.
        promptSuppressedRef.current = true;
        setLocationError("Location sharing is off — students won't see your live position.");
        stopSharingLocation();
      },
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 10000 },
    );
    setSharingLocation(true);
    setLocationError(null);
    sendIntervalRef.current = setInterval(() => {
      const pos = lastPositionRef.current;
      if (pos && auth) {
        api.updateLocation(auth.token, pos.lat, pos.lng).catch(() => {});
      }
    }, LOCATION_SEND_INTERVAL_MS);
  };

  // The actual trigger for sharing: having at least one active
  // out_for_delivery order, not login and not app-open in general — this
  // fires whenever that first becomes true, whether that's a fresh
  // dispatch arriving while the app is already open, or the app being
  // (re)opened when orders already exist. Explicit context first: if the
  // browser has already remembered a real "granted"/"denied" answer from a
  // previous session (checked via the Permissions API, when available),
  // skip repeating the ask — re-explaining something already decided is
  // nagging, not "at a sensible moment."
  useEffect(() => {
    if (!hasActiveOrders) {
      stopSharingLocation();
      setShowLocationPrompt(false);
      return;
    }
    if (sharingLocation || promptSuppressedRef.current) return;

    let cancelled = false;
    if (navigator.permissions?.query) {
      navigator.permissions
        .query({ name: "geolocation" })
        .then((result) => {
          if (cancelled) return;
          if (result.state === "granted") {
            startSharingLocation();
          } else if (result.state === "denied") {
            promptSuppressedRef.current = true;
            setLocationError("Location sharing is off — students won't see your live position.");
          } else {
            setShowLocationPrompt(true);
          }
        })
        .catch(() => {
          if (!cancelled) setShowLocationPrompt(true);
        });
    } else {
      setShowLocationPrompt(true);
    }
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasActiveOrders]);

  useEffect(() => stopSharingLocation, []);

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
        <button onClick={() => logout()} className="text-sm text-navy/50 font-medium">
          Log out
        </button>
      </header>

      <main className="px-page py-page pb-12">
        {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

        {/* Real context before the browser's own permission dialog, at the
            moment it actually matters (an active delivery), not on login —
            see CLAUDE.md's Driver flow Stage 4. */}
        {showLocationPrompt && (
          <Card className="mb-4">
            <p className="text-base font-bold text-navy mb-1">Share your location?</p>
            <p className="text-sm text-navy/60 mb-3">
              Students can see you approaching on their tracking map while you deliver. Only shared while you have an
              active order, never after.
            </p>
            <div className="flex gap-2">
              <Button
                variant="secondary"
                fullWidth
                onClick={() => {
                  promptSuppressedRef.current = true;
                  setShowLocationPrompt(false);
                }}
              >
                Not now
              </Button>
              <Button fullWidth onClick={startSharingLocation}>
                Share location
              </Button>
            </div>
          </Card>
        )}

        {locationError && <p className="text-sm text-navy/40 mb-3">{locationError}</p>}

        <UpcomingPickups token={auth.token} version={upcomingVersion} />

        {groups.length === 0 && !error && (
          <p className="text-center text-navy/40 py-16 text-lg">No orders out for delivery right now.</p>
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
