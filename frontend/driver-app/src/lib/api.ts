import type { Order, WhoAmI } from "./types";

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
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const api = {
  whoAmI: (token: string) => request<WhoAmI>(token, "/api/driver/me/"),
  listMyOrders: (token: string) => request<Order[]>(token, "/api/driver/orders/"),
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
