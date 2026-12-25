import type {
  ActiveDeal,
  College,
  GroupPreview,
  GroupState,
  CreatePaymentIntentResponse,
  Order,
  OrderHistoryEntry,
  Paginated,
  OtpVerifyResponse,
  PaymentConfigResponse,
  PaymentMethod,
  PaymentMode,
  PushConfigResponse,
  RestaurantBySlug,
  RestaurantMenu,
  RestaurantSummary,
  SlotOccurrence,
  StudentProfile,
  StudentProfileUpdate,
  StudentStats,
} from "./types";
import type { MyFeedbackIndex, MyRating, OrderFeedback, ProblemReportView, RatingValue } from "./feedback";
import type { LiveActivitySnapshot } from "./liveActivityCore";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
export const WS_BASE_URL = import.meta.env.VITE_WS_BASE_URL ?? "ws://localhost:8000";

export class ApiError extends Error {
  status: number;
  detail: string;
  // Stable machine-readable error code from the backend (e.g.
  // "payment_already_used", "total_changed"), when it sends one.
  code: string | null;

  constructor(status: number, detail: string, code: string | null = null) {
    super(detail);
    this.status = status;
    this.detail = detail;
    this.code = code;
  }
}

// A 401 on a request that carried a student session token means that token
// is no longer valid (revoked / expired session) — the backend returns 401,
// not 403, for that now. AuthContext registers a handler that logs out, and
// RequireAuth then bounces to /login (same path as a manual log-out). 403 is
// deliberately NOT treated as logged-out: it's also a legitimate "you're
// not allowed to do that" answer for a valid session.
// The handler gets the token that was rejected, so a late 401 for an old
// session can't log out a newer one.
let unauthorizedHandler: ((rejectedToken: string) => void) | null = null;

export function setUnauthorizedHandler(handler: ((rejectedToken: string) => void) | null) {
  unauthorizedHandler = handler;
}

export function notifyUnauthorized(rejectedToken: string) {
  unauthorizedHandler?.(rejectedToken);
}

function bearerToken(headers: HeadersInit | undefined): string | null {
  if (!headers) return null;
  const value = new Headers(headers).get("Authorization");
  return value?.startsWith("Bearer ") ? value.slice("Bearer ".length) : null;
}

// Friendly copy for checkout/payment failures. The backend's own `detail`
// is already user-facing (never provider text), but a few statuses deserve
// clearer wording than a raw validation message.
export function friendlyCheckoutError(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError)) return fallback;
  if (err.status === 429) return "Too many payment attempts — please wait a few minutes and try again.";
  if (err.status === 502 || err.code === "payment_provider_error") {
    return "We couldn't reach the payment provider. Nothing was charged — please try again in a moment.";
  }
  if (err.code === "total_changed") return "Prices changed while you were paying — nothing was charged. Please review your order and pay again.";
  if (err.code === "payment_already_used") return "This payment was already used for an order. Check your order history.";
  if (err.status === 409) return err.detail || "Something changed while you were checking out — please try again.";
  if (err.status === 400) {
    return err.detail ? `Please check your order: ${err.detail}` : "Please check your order and try again.";
  }
  return err.detail || fallback;
}

function firstMessage(value: unknown, depth = 0): string | null {
  if (typeof value === "string") return value;
  if (depth > 4 || value === null || typeof value !== "object") return null;
  for (const inner of Array.isArray(value) ? value : Object.values(value)) {
    const found = firstMessage(inner, depth + 1);
    if (found) return found;
  }
  return null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      // FormData (problem-report photo upload) needs the browser's own
      // multipart boundary, so no JSON Content-Type for it.
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...init?.headers,
    },
  });

  if (!response.ok) {
    let detail = response.statusText;
    let code: string | null = null;
    try {
      const body = await response.json();
      if (typeof body.code === "string") code = body.code;
      if (typeof body.detail === "string") {
        detail = body.detail;
      } else {
        // DRF's default validation-error shape has no top-level "detail" —
        // it's {field: ["message", ...]} or {non_field_errors: ["message"]}
        // directly. Surfacing the raw JSON blob here read as a confusing,
        // decline-sounding error on the post-payment order-placement step
        // (see CheckoutScreen/PaymentStep's custom-location bug) even
        // though nothing about the payment itself had failed — pull the
        // first real message out instead.
        // Nested errors (e.g. items[3].quantity) come as objects/arrays of
        // objects: dig for the first string instead of dumping JSON.
        detail = firstMessage(body) ?? "Please check your order and try again.";
      }
    } catch {
      // response had no JSON body
    }
    const sentToken = bearerToken(init?.headers);
    if (response.status === 401 && sentToken) notifyUnauthorized(sentToken);
    throw new ApiError(response.status, detail, code);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

function authHeader(token: string): HeadersInit {
  return { Authorization: `Bearer ${token}` };
}

// Both absent = ASAP. Both present = a specific slot occurrence from
// getRestaurantSlots(), re-validated server-side (belongs to the
// restaurant, active, not past its cutoff).
export interface SlotChoicePayload {
  delivery_slot_id?: number;
  scheduled_for?: string;
}

export const api = {
  listColleges: () => request<College[]>("/api/colleges/"),
  listRestaurants: () => request<RestaurantSummary[]>("/api/restaurants/"),
  getRestaurantMenu: (restaurantId: number) => request<RestaurantMenu>(`/api/restaurants/${restaurantId}/menu/`),

  // Share-link lookup for /r/:slug (see RestaurantLinkScreen). 404 = unknown slug.
  getRestaurantBySlug: (slug: string) =>
    request<RestaurantBySlug>(`/api/restaurants/by-slug/${encodeURIComponent(slug)}/`),

  // Lightweight config-style endpoint (same pattern as getPaymentConfig) so
  // CartScreen/CheckoutScreen can show the live food discount without
  // fetching the whole menu, which they don't otherwise need.
  getActiveDeal: (restaurantId: number) =>
    request<{ active_deal: ActiveDeal | null }>(`/api/restaurants/${restaurantId}/active-deal/`),

  // Orderable delivery-slot occurrences (today/tomorrow, cutoff not yet
  // passed). Empty when the restaurant hasn't set any up — ASAP only.
  getRestaurantSlots: (restaurantId: number) => request<SlotOccurrence[]>(`/api/restaurants/${restaurantId}/slots/`),

  requestOtp: (phoneNumber: string) =>
    request<{ status: string }>("/api/auth/request-otp/", {
      method: "POST",
      body: JSON.stringify({ phone_number: phoneNumber }),
    }),

  verifyOtp: (phoneNumber: string, code: string, referralCode?: string) =>
    request<OtpVerifyResponse>("/api/auth/verify-otp/", {
      method: "POST",
      body: JSON.stringify({ phone_number: phoneNumber, code, referral_code: referralCode ?? "" }),
    }),

  // Ends this device's session server-side (deletes the StudentSession
  // row). AuthContext.logout calls it best-effort after clearing local
  // state, so logging out still works offline.
  logout: (token: string) => request<void>("/api/auth/logout/", { method: "POST", headers: authHeader(token) }),

  // Server prices the charge (never a client amount): mode "service_fee"
  // (cash/card on delivery) or "pay_now" (food + fee, needs the cart).
  // The intent is only authorized client-side; it's captured when the
  // restaurant accepts and released if it doesn't.
  createPaymentIntent: (
    token: string,
    payload: { mode: PaymentMode; restaurant_id: number; items?: GroupLineInput[] },
  ) =>
    request<CreatePaymentIntentResponse>("/api/payments/create-intent/", {
      method: "POST",
      body: JSON.stringify(payload),
      headers: authHeader(token),
    }),

  // Group checkout (host, locked cart): priced from the group's own cart.
  createGroupPaymentIntent: (token: string, code: string, mode: PaymentMode) =>
    request<CreatePaymentIntentResponse>(`/api/groups/${encodeURIComponent(code)}/payment-intent/`, {
      method: "POST",
      body: JSON.stringify({ mode }),
      headers: authHeader(token),
    }),

  getPaymentConfig: (token: string) => request<PaymentConfigResponse>("/api/payments/config/", { headers: authHeader(token) }),

  // Always explicit about the period (the backend would default to the
  // current year, but the Stats screen owns which period is shown).
  getStudentStats: (token: string, period: { year: number } | "all") =>
    request<StudentStats>(
      `/api/students/me/stats/${period === "all" ? "?period=all" : `?year=${period.year}`}`,
      { headers: authHeader(token) },
    ),

  getStudentProfile: (token: string) => request<StudentProfile>("/api/students/me/", { headers: authHeader(token) }),

  // Partial update — pass just the field(s) that changed (a name from the
  // signup step or ProfileScreen, or a notification-preference toggle from
  // Settings). Same endpoint/shape for all three call sites.
  updateStudentProfile: (token: string, update: StudentProfileUpdate) =>
    request<StudentProfile>("/api/students/me/", {
      method: "PATCH",
      body: JSON.stringify(update),
      headers: authHeader(token),
    }),

  placeOrder: (
    token: string,
    payload: {
      restaurant_id: number;
      // Exactly one of drop_point_id OR the custom_lat/custom_lng pair,
      // mutually exclusive and re-validated server-side (including the
      // 15km geofence — see OrderCreateSerializer.validate) — a custom
      // (geocoded, off the fixed college list) drop-off, per CLAUDE.md's
      // "Custom student location" section.
      drop_point_id?: number;
      custom_lat?: number;
      custom_lng?: number;
      custom_address?: string;
      payment_method: PaymentMethod;
      // Attribution, e.g. "wa" from a restaurant's WhatsApp share link.
      source?: string;
      // Absent when the fee is fully covered by a referral credit — the
      // server decides this itself from the student's own balance, this
      // is never a client-side choice.
      payment_intent_id?: string;
      // Each line is either a plain menu item OR a bundle (mutually
      // exclusive, enforced server-side too — see OrderItemInputSerializer)
      // — a bundle is one sellable unit, quantity multiplies the whole
      // bundle, never its constituents.
      items: (
        | { menu_item_id: number; bundle_id?: undefined; quantity: number; notes?: string }
        | { bundle_id: number; menu_item_id?: undefined; quantity: number; notes?: string }
      )[];
    } & SlotChoicePayload,
  ) =>
    request<Order>("/api/orders/", {
      method: "POST",
      body: JSON.stringify(payload),
      headers: authHeader(token),
    }),

  // Student-authenticated: 401 without/with a dead token, 404 unless the
  // caller placed the order or is a member of its group order.
  getOrder: (token: string, orderId: number) =>
    request<Order>(`/api/orders/${orderId}/`, { headers: authHeader(token) }),

  // Single-use, 60 s WebSocket tickets (see lib/ws.ts). One per connect
  // attempt — never reused across reconnects.
  getOrderWsTicket: (token: string, orderId: number) =>
    request<WsTicket>(`/api/ws-tickets/orders/${orderId}/`, { method: "POST", headers: authHeader(token) }),
  // iOS Live Activity (apps/liveactivities; lib/liveActivity.ts) — same
  // visibility rule as getOrder.
  getLiveActivity: (token: string, orderId: number) =>
    request<LiveActivitySnapshot>(`/api/live-activities/orders/${orderId}/`, { headers: authHeader(token) }),
  registerLiveActivityToken: (token: string, orderId: number, pushToken: string) =>
    request<void>(`/api/live-activities/orders/${orderId}/token/`, {
      method: "POST",
      body: JSON.stringify({ token: pushToken }),
      headers: authHeader(token),
    }),
  getGroupWsTicket: (token: string, code: string) =>
    request<WsTicket>(`/api/ws-tickets/groups/${encodeURIComponent(code)}/`, { method: "POST", headers: authHeader(token) }),

  cancelOrder: (token: string, orderId: number) =>
    request<Order>(`/api/orders/${orderId}/cancel/`, { method: "POST", headers: authHeader(token) }),

  // ---- Ratings + "Problem with my order" (apps/feedback). 404 unless the
  // caller placed the order or is a member of its group order. ----
  getOrderFeedback: (token: string, orderId: number) =>
    request<OrderFeedback>(`/api/orders/${orderId}/feedback/`, { headers: authHeader(token) }),
  rateOrder: (token: string, orderId: number, payload: { value: RatingValue; tags: string[]; comment: string }) =>
    request<MyRating>(`/api/orders/${orderId}/rating/`, {
      method: "PUT",
      body: JSON.stringify(payload),
      headers: authHeader(token),
    }),
  reportProblem: (token: string, orderId: number, form: FormData) =>
    request<ProblemReportView>(`/api/orders/${orderId}/problem-reports/`, {
      method: "POST",
      body: form,
      headers: authHeader(token),
    }),
  getMyFeedback: (token: string) => request<MyFeedbackIndex>("/api/feedback/mine/", { headers: authHeader(token) }),

  // Paginated, most recent first (20 per page by default, max 100).
  getOrderHistory: (token: string, page = 1, pageSize?: number) =>
    request<Paginated<OrderHistoryEntry>>(
      `/api/orders/mine/?page=${page}${pageSize ? `&page_size=${pageSize}` : ""}`,
      { headers: authHeader(token) },
    ),

  getPushConfig: () => request<PushConfigResponse>("/api/push/config/"),

  subscribeToPush: (token: string, subscription: PushSubscriptionJSON) =>
    request<void>("/api/push/subscribe/", {
      method: "POST",
      body: JSON.stringify(subscription),
      headers: authHeader(token),
    }),

  // ---- Group orders (shared cart). Every call is student-authenticated;
  // a non-member only ever gets the preview (GET) or can join. ----
  createGroup: (
    token: string,
    payload: {
      restaurant_id: number;
      drop_point_id?: number;
      custom_lat?: number;
      custom_lng?: number;
      custom_address?: string;
      items?: GroupLineInput[];
    } & SlotChoicePayload,
  ) => request<GroupState>("/api/groups/", { method: "POST", body: JSON.stringify(payload), headers: authHeader(token) }),

  getGroup: (token: string, code: string) =>
    request<GroupState | GroupPreview>(`/api/groups/${encodeURIComponent(code)}/`, { headers: authHeader(token) }),

  joinGroup: (token: string, code: string) => groupPost(token, code, "join/"),
  leaveGroup: (token: string, code: string) => request<void>(`/api/groups/${encodeURIComponent(code)}/leave/`, { method: "POST", headers: authHeader(token) }),
  lockGroup: (token: string, code: string) => groupPost(token, code, "lock/"),
  unlockGroup: (token: string, code: string) => groupPost(token, code, "unlock/"),
  cancelGroup: (token: string, code: string) => groupPost(token, code, "cancel/"),

  updateGroupSlot: (token: string, code: string, slot: { delivery_slot_id: number | null; scheduled_for: string | null }) =>
    request<GroupState>(`/api/groups/${encodeURIComponent(code)}/`, { method: "PATCH", body: JSON.stringify(slot), headers: authHeader(token) }),

  addGroupLine: (token: string, code: string, line: GroupLineInput) => groupPost(token, code, "items/", line),

  updateGroupLine: (token: string, code: string, lineId: number, changes: { quantity?: number; notes?: string }) =>
    request<GroupState>(`/api/groups/${encodeURIComponent(code)}/items/${lineId}/`, {
      method: "PATCH",
      body: JSON.stringify(changes),
      headers: authHeader(token),
    }),

  removeGroupLine: (token: string, code: string, lineId: number) =>
    request<GroupState>(`/api/groups/${encodeURIComponent(code)}/items/${lineId}/`, { method: "DELETE", headers: authHeader(token) }),

  // Host only, cart must be locked. Same payment fields as placeOrder —
  // restaurant, drop-off and items come from the group server-side.
  checkoutGroup: (
    token: string,
    code: string,
    payload: { payment_method: PaymentMethod; payment_intent_id?: string; source?: string } & SlotChoicePayload,
  ) =>
    request<Order>(`/api/groups/${encodeURIComponent(code)}/checkout/`, {
      method: "POST",
      body: JSON.stringify(payload),
      headers: authHeader(token),
    }),
};

export interface WsTicket {
  ticket: string;
  expires_in: number;
}

export type GroupLineInput =
  | { menu_item_id: number; bundle_id?: undefined; quantity: number; notes?: string }
  | { bundle_id: number; menu_item_id?: undefined; quantity: number; notes?: string };

function groupPost(token: string, code: string, path: string, body?: unknown) {
  return request<GroupState>(`/api/groups/${encodeURIComponent(code)}/${path}`, {
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
    headers: authHeader(token),
  });
}
