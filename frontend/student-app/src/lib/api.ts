import type { College, CreatePaymentIntentResponse, Order, RestaurantMenu, RestaurantSummary } from "./types";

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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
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
  listColleges: () => request<College[]>("/api/colleges/"),
  listRestaurants: () => request<RestaurantSummary[]>("/api/restaurants/"),
  getRestaurantMenu: (restaurantId: number) => request<RestaurantMenu>(`/api/restaurants/${restaurantId}/menu/`),

  createPaymentIntent: () =>
    request<CreatePaymentIntentResponse>("/api/payments/create-intent/", { method: "POST" }),

  placeOrder: (payload: {
    student_phone_number: string;
    restaurant_id: number;
    drop_point_id: number;
    payment_method: "cash" | "card";
    payment_intent_id: string;
    items: { menu_item_id: number; quantity: number }[];
  }) => request<Order>("/api/orders/", { method: "POST", body: JSON.stringify(payload) }),

  getOrder: (orderId: number) => request<Order>(`/api/orders/${orderId}/`),
};
