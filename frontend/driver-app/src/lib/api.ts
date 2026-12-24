import type { Order, UpcomingPickup, WhoAmI } from "./types";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
export const WS_BASE_URL = import.meta.env.VITE_WS_BASE_URL ?? "ws://localhost:8000";

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

// Invalid/revoked driver tokens come back as 401 (link regenerated, driver
// deactivated or deleted). AuthProvider registers a handler here so *every*
// authenticated call — not just the ones a screen happens to check — sends
// the driver back to /login. The handler receives the token the failing
// request used, so a 401 for a *candidate* token on the login screen (not
// the stored one) doesn't log anyone out.
type UnauthorizedHandler = (token: string) => void;
let unauthorizedHandler: UnauthorizedHandler | null = null;

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null) {
  unauthorizedHandler = handler;
}

async function request<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...init?.headers,
    },
  });

  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail ?? JSON.stringify(body);
    } catch {
      // response had no JSON body
    }
    if (response.status === 401) unauthorizedHandler?.(token);
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const api = {
  // Single-use, 60s WebSocket ticket — fetched fresh before every connect
  // attempt (see lib/ws.ts); never reused across reconnects.
  wsTicket: (token: string) =>
    request<{ ticket: string; expires_in: number }>(token, "/api/ws-tickets/driver/", { method: "POST" }),
  whoAmI: (token: string) => request<WhoAmI>(token, "/api/driver/me/"),
  listMyOrders: (token: string) => request<Order[]>(token, "/api/driver/orders/"),
  listUpcoming: (token: string) => request<UpcomingPickup[]>(token, "/api/driver/upcoming/"),
  markDelivered: (token: string, orderId: number) =>
    request<Order>(token, `/api/driver/orders/${orderId}/delivered/`, { method: "POST" }),
  // Backend silently no-ops (stores/broadcasts nothing) if this driver has
  // no active out_for_delivery order right now — see CLAUDE.md's Driver
  // flow Stage 4 — so callers don't need to branch on the response here.
  updateLocation: (token: string, lat: number, lng: number) =>
    request<{ stored: boolean }>(token, "/api/driver/location/", {
      method: "POST",
      body: JSON.stringify({ lat, lng }),
    }),
};
