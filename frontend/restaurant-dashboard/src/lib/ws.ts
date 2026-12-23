import { api, ApiError, WS_BASE_URL } from "./api";

// Restaurant WebSocket with single-use tickets.
//
// The dashboard token never goes into a WS URL anymore (URLs end up in
// proxy/access logs). Every connect attempt — the first one and every
// reconnect — first POSTs /api/ws-tickets/restaurant/ (Bearer token) for a
// fresh 60s, single-use ticket and opens /ws/restaurant/?ticket=…. A
// ticket is never reused across attempts.
//
// Close/error handling:
// - ticket fetch 401 / close 4401 → `onUnauthorized(token)` (AuthContext.
//   handleUnauthorized). true = really revoked, user logged out → stop.
//   false = the token was merely rotated (or the check was inconclusive):
//   if the caller's effect has been torn down meanwhile (token swap), stop;
//   otherwise reconnect with a fresh ticket.
// - ticket fetch 404 / close 4004 → no longer allowed → stop.
// - anything else (1006 handshake rejections, network drops, 5xx) →
//   capped exponential backoff, new ticket next time.

export interface RestaurantSocketOptions {
  token: string;
  onMessage: (msg: any) => void; // eslint-disable-line @typescript-eslint/no-explicit-any
  /** `isReconnect` is true for every successful open after the first. */
  onOpen?: (isReconnect: boolean) => void;
  onDisconnect?: () => void;
  onUnauthorized: (rejectedToken: string) => Promise<boolean>;
}

const MAX_BACKOFF_MS = 30000;

/** Opens (and keeps reopening) the restaurant socket. Returns a stop function for effect cleanup. */
export function openRestaurantSocket({ token, onMessage, onOpen, onDisconnect, onUnauthorized }: RestaurantSocketOptions): () => void {
  let stopped = false;
  let ws: WebSocket | null = null;
  let retry: ReturnType<typeof setTimeout> | undefined;
  let attempt = 0;
  let hasOpened = false;

  const scheduleReconnect = () => {
    if (stopped) return;
    retry = setTimeout(connect, Math.min(MAX_BACKOFF_MS, 1000 * 2 ** attempt++));
  };

  const handleUnauthorized = async () => {
    const revoked = await onUnauthorized(token);
    if (!revoked) scheduleReconnect(); // no-op if the effect was torn down (token rotated)
  };

  async function connect() {
    let ticket: string;
    try {
      ticket = (await api.createWsTicket(token)).ticket;
    } catch (err) {
      if (stopped) return;
      if (err instanceof ApiError && err.status === 401) return void handleUnauthorized();
      if (err instanceof ApiError && err.status === 404) return;
      scheduleReconnect();
      return;
    }
    // Unmounted (or StrictMode's simulated unmount) while the ticket was
    // in flight → never open the socket; the unused ticket just expires.
    if (stopped) return;

    const socket = new WebSocket(`${WS_BASE_URL}/ws/restaurant/?ticket=${encodeURIComponent(ticket)}`);
    ws = socket;
    socket.onopen = () => {
      onOpen?.(hasOpened);
      hasOpened = true;
      attempt = 0;
    };
    socket.onmessage = (event) => {
      let msg: unknown;
      try {
        msg = JSON.parse(event.data);
      } catch {
        return;
      }
      onMessage(msg);
    };
    socket.onclose = (event) => {
      if (ws === socket) ws = null;
      onDisconnect?.();
      if (stopped) return;
      if (event.code === 4401) return void handleUnauthorized();
      if (event.code === 4004) return;
      scheduleReconnect();
    };
  }

  void connect();
  return () => {
    stopped = true;
    clearTimeout(retry);
    ws?.close();
  };
}
