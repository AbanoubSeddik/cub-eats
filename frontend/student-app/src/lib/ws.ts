import { ApiError, notifyUnauthorized, WS_BASE_URL, type WsTicket } from "./api";

/** Close code sent after accept when the student's session was ended. */
export const WS_CLOSE_REVOKED = 4401;
/** Close code: no longer allowed for this resource (e.g. removed group member). */
export const WS_CLOSE_FORBIDDEN = 4004;

export type StopReason = "revoked" | "forbidden";

export interface TicketedSocketOptions {
  /** Session token — only used to scope the logout on 4401. */
  token: string;
  /** POSTs for a fresh single-use ticket. Called once per connect attempt. */
  fetchTicket: () => Promise<WsTicket>;
  /** WS path without query, e.g. `/ws/orders/12/`. */
  path: string;
  /** Delay before reconnect attempt `n` (1 = first retry). */
  backoffMs: (attempt: number) => number;
  onOpen?: (info: { reconnected: boolean }) => void;
  onMessage?: (event: MessageEvent) => void;
  /** Every drop / failed attempt that WILL be retried. */
  onDisconnect?: () => void;
  /** Gave up for good (no further reconnects). */
  onStop?: (reason: StopReason) => void;
}

/**
 * Opens a WebSocket authenticated by a single-use ticket (valid 60 s) and
 * keeps it alive with reconnect + backoff. A NEW ticket is fetched before
 * every attempt — tickets are never reused across reconnects.
 *
 * Stops for good (no reconnect) when:
 *   - the ticket fetch answers 401 (session invalid — api.ts has already
 *     triggered the logout) or 404 (not allowed for this order/group);
 *   - the socket closes with 4401 (session revoked → logout) or 4004.
 * Anything else (network error, 1006 handshake rejection, server restart)
 * retries with a fresh ticket; if access is really gone, that ticket fetch
 * returns 401/404 and we stop there.
 *
 * Returns a cleanup function. Cleanup is safe at any point — including
 * while a ticket fetch is still in flight (the socket is then never
 * opened), so React StrictMode's mount/unmount/mount never leaks a socket.
 */
export function openTicketedSocket(opts: TicketedSocketOptions): () => void {
  let stopped = false;
  let socket: WebSocket | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | undefined;
  let failures = 0;
  let everOpened = false;

  const stop = (reason: StopReason) => {
    stopped = true;
    opts.onStop?.(reason);
  };

  const scheduleRetry = () => {
    if (stopped) return;
    opts.onDisconnect?.();
    failures += 1;
    retryTimer = setTimeout(connect, opts.backoffMs(failures));
  };

  const connect = () => {
    if (stopped) return;
    opts
      .fetchTicket()
      .then(({ ticket }) => {
        if (stopped) return; // unmounted while the ticket was in flight
        const ws = new WebSocket(`${WS_BASE_URL}${opts.path}?ticket=${encodeURIComponent(ticket)}`);
        socket = ws;
        ws.onopen = () => {
          if (stopped) return;
          const reconnected = everOpened || failures > 0;
          everOpened = true;
          failures = 0;
          opts.onOpen?.({ reconnected });
        };
        ws.onmessage = (event) => {
          if (!stopped) opts.onMessage?.(event);
        };
        ws.onclose = (event) => {
          if (stopped || socket !== ws) return;
          socket = null;
          if (event.code === WS_CLOSE_REVOKED) {
            notifyUnauthorized(opts.token);
            stop("revoked");
          } else if (event.code === WS_CLOSE_FORBIDDEN) {
            stop("forbidden");
          } else {
            scheduleRetry();
          }
        };
      })
      .catch((err) => {
        if (stopped) return;
        if (err instanceof ApiError && err.status === 401) {
          // request() already called notifyUnauthorized for this token.
          stop("revoked");
        } else if (err instanceof ApiError && err.status === 404) {
          stop("forbidden");
        } else {
          scheduleRetry();
        }
      });
  };

  connect();

  return () => {
    stopped = true;
    clearTimeout(retryTimer);
    const ws = socket;
    socket = null;
    ws?.close();
  };
}
