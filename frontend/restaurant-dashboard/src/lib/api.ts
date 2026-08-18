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
  whoAmI: (token: string) => request<WhoAmI>(token, "/api/dashboard/me/"),
  listQueue: (token: string) => request<Order[]>(token, "/api/dashboard/queue/"),
  acceptOrder: (token: string, orderId: number) =>
    request<Order>(token, `/api/orders/${orderId}/accept/`, { method: "POST" }),
  refuseOrder: (token: string, orderId: number, reason: string) =>
    request<Order>(token, `/api/orders/${orderId}/refuse/`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  outForDelivery: (token: string, orderId: number) =>
    request<Order>(token, `/api/orders/${orderId}/out-for-delivery/`, { method: "POST" }),
  setActive: (token: string, isActive: boolean) =>
    request<{ is_active: boolean }>(token, "/api/dashboard/status/", {
      method: "PATCH",
      body: JSON.stringify({ is_active: isActive }),
    }),
  sendRushHourAlert: (token: string, message: string) =>
    request<{ sent: number }>(token, "/api/dashboard/rush-hour-alert/", {
      method: "POST",
      body: JSON.stringify({ message }),
    }),
};
