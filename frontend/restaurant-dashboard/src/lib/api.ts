import type { OnlinePaymentsStatus, AlertSettings, Bundle, DailyReport, DashboardLinkResponse, Deal, DeliverySlot, DiscountType, Driver, DriverWithLink, MenuItem, Order, OrderStatus, Paginated, TopItemsResponse, WhoAmI } from "./types";
import type { FeedbackAnalytics, OrderFeedbackIndex } from "./feedback";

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

// Invalid/revoked dashboard token → 401 (the backend used to answer 403).
// Every authenticated call funnels through request(), so a single
// registered handler (AuthContext) gets told about every 401 together with
// the token that was rejected, and decides whether that really means "this
// tab's session is gone" (see AuthContext.handleUnauthorized — a token that
// was just rotated by this tab must NOT log it out). 403 is deliberately
// not routed here: it now means "authenticated, but not allowed".
type UnauthorizedHandler = (rejectedToken: string) => void;
let unauthorizedHandler: UnauthorizedHandler | null = null;

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null) {
  unauthorizedHandler = handler;
}

interface RequestOptions {
  /** Don't notify the unauthorized handler (the handler's own re-check, and the login screen trying a candidate token). */
  silentUnauthorized?: boolean;
}

async function request<T>(token: string, path: string, init?: RequestInit, options?: RequestOptions): Promise<T> {
  // FormData bodies (menu-item create/update, when an image is attached)
  // must NOT get an explicit Content-Type — the browser sets its own with
  // the multipart boundary the server needs to parse it. Every other call
  // site still sends plain JSON, unaffected.
  const isFormData = init?.body instanceof FormData;
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      ...(isFormData ? {} : { "Content-Type": "application/json" }),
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
    if (response.status === 401 && !options?.silentUnauthorized) unauthorizedHandler?.(token);
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const api = {
  whoAmI: (token: string) => request<WhoAmI>(token, "/api/dashboard/me/"),
  // Same endpoint, but a 401 is only reported to the caller — for the
  // login screen (trying a candidate token) and AuthContext's own
  // "is this token really revoked?" re-check.
  whoAmISilent: (token: string) => request<WhoAmI>(token, "/api/dashboard/me/", undefined, { silentUnauthorized: true }),

  // Single-use, 60s ticket for opening /ws/restaurant/ (see lib/ws.ts).
  // Fetched fresh before every connect attempt, never reused.
  createWsTicket: (token: string) =>
    request<{ ticket: string; expires_in: number }>(token, "/api/ws-tickets/restaurant/", { method: "POST" }),

  // Rotates this restaurant's own dashboard token. The old token dies
  // immediately everywhere (other tabs/devices get WS close 4401). Call it
  // through AuthContext.rotateToken, which swaps the new token in and keeps
  // this tab from logging itself out on the 4401 its own old sockets get.
  regenerateDashboardLink: (token: string) =>
    request<DashboardLinkResponse>(token, "/api/dashboard/regenerate-link/", { method: "POST" }),
  listQueue: (token: string) => request<Order[]>(token, "/api/dashboard/queue/"),
  // `q` free-text OR-matches order number/student name/phone/driver name
  // server-side (see apps/orders/views.DashboardOrderHistoryView) — one
  // search box covers all of those from the caller's side. Both filters
  // optional and combinable (AND together).
  // Paginated (20 per page). Phone-number matching only covers recent
  // orders (DASHBOARD_PHONE_VISIBLE_DAYS); older rows come back with a
  // masked student_phone_number and student_phone_masked: true. `q` is
  // capped at 100 characters server-side.
  listOrderHistory: (token: string, filters: { q?: string; status?: OrderStatus }, page = 1) => {
    const params = new URLSearchParams();
    if (filters.q) params.set("q", filters.q.slice(0, 100));
    if (filters.status) params.set("status", filters.status);
    params.set("page", String(page));
    return request<Paginated<Order>>(token, `/api/dashboard/orders/?${params.toString()}`);
  },
  // apps/feedback: rating + problem category per History order (ids of the
  // orders currently listed, max 200) and the Analytics satisfaction card.
  getOrderFeedback: (token: string, orderIds: number[]) =>
    request<OrderFeedbackIndex>(token, `/api/dashboard/feedback/?order_ids=${orderIds.join(",")}`),
  getFeedbackAnalytics: (token: string) => request<FeedbackAnalytics>(token, "/api/dashboard/analytics/feedback/"),
  getTopItems: (token: string) => request<TopItemsResponse>(token, "/api/dashboard/analytics/top-items/"),
  // `date` is YYYY-MM-DD in Europe/Berlin; omitted = today. Future dates
  // are rejected server-side (400), so the date picker caps at today.
  getDailyReport: (token: string, date?: string) =>
    request<DailyReport>(token, `/api/dashboard/report/daily/${date ? `?date=${encodeURIComponent(date)}` : ""}`),
  // prepMinutes: 5–120 (validated server-side); omitted = the restaurant's default.
  acceptOrder: (token: string, orderId: number, prepMinutes?: number) =>
    request<Order>(token, `/api/orders/${orderId}/accept/`, {
      method: "POST",
      body: JSON.stringify(prepMinutes === undefined ? {} : { prep_minutes: prepMinutes }),
    }),
  // "+10 min" / "Ready now" on an accepted order (rate-limited server-side).
  adjustReadyTime: (token: string, orderId: number, change: { action: "delay"; minutes: number } | { action: "ready_now" }) =>
    request<Order>(token, `/api/orders/${orderId}/ready-time/`, { method: "POST", body: JSON.stringify(change) }),
  getPrepSettings: (token: string) => request<{ default_prep_minutes: number }>(token, "/api/dashboard/prep-settings/"),
  updatePrepSettings: (token: string, defaultPrepMinutes: number) =>
    request<{ default_prep_minutes: number }>(token, "/api/dashboard/prep-settings/", {
      method: "PATCH",
      body: JSON.stringify({ default_prep_minutes: defaultPrepMinutes }),
    }),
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
  listMenuItems: (token: string) => request<MenuItem[]>(token, "/api/dashboard/menu-items/"),

  createMenuItem: (token: string, data: { name: string; price: string; image?: File }) => {
    const form = new FormData();
    form.append("name", data.name);
    form.append("price", data.price);
    if (data.image) form.append("image", data.image);
    return request<MenuItem>(token, "/api/dashboard/menu-items/", { method: "POST", body: form });
  },

  // FormData for every field, not just when an image is attached — a
  // plain availability toggle (no image) works exactly the same way
  // through this one call, no branching needed on the caller's side.
  updateMenuItem: (
    token: string,
    id: number,
    changes: { name?: string; price?: string; is_available?: boolean; image?: File },
  ) => {
    const form = new FormData();
    if (changes.name !== undefined) form.append("name", changes.name);
    if (changes.price !== undefined) form.append("price", changes.price);
    if (changes.is_available !== undefined) form.append("is_available", String(changes.is_available));
    if (changes.image) form.append("image", changes.image);
    return request<MenuItem>(token, `/api/dashboard/menu-items/${id}/`, { method: "PATCH", body: form });
  },

  deleteMenuItem: (token: string, id: number) =>
    request<void>(token, `/api/dashboard/menu-items/${id}/`, { method: "DELETE" }),

  listDeals: (token: string) => request<Deal[]>(token, "/api/dashboard/deals/"),

  createDeal: (
    token: string,
    data: { title: string; discount_type: DiscountType; discount_value: string; starts_at: string; ends_at: string; announce?: boolean },
  ) => request<Deal & { announced_to?: number }>(token, "/api/dashboard/deals/", { method: "POST", body: JSON.stringify(data) }),

  updateDeal: (
    token: string,
    id: number,
    changes: Partial<{ title: string; discount_type: DiscountType; discount_value: string; starts_at: string; ends_at: string }>,
  ) => request<Deal>(token, `/api/dashboard/deals/${id}/`, { method: "PATCH", body: JSON.stringify(changes) }),

  deleteDeal: (token: string, id: number) => request<void>(token, `/api/dashboard/deals/${id}/`, { method: "DELETE" }),

  listBundles: (token: string) => request<Bundle[]>(token, "/api/dashboard/bundles/"),

  // `items` is JSON-stringified into a single form field rather than sent
  // as real nested form fields — multipart/form-encoding doesn't carry a
  // list-of-objects shape on its own, and this endpoint always goes
  // through FormData (an image may be attached, same posture as
  // createMenuItem above) even for a bundle with no photo. The backend
  // (see apps/restaurants/views.py's _parse_bundle_items) unpacks it back
  // into a real list before validating.
  createBundle: (
    token: string,
    data: {
      name: string;
      price: string;
      items: { menu_item_id: number; quantity: number }[];
      // ISO strings, both-or-neither — see the backend's models.Bundle
      // docstring. Simply omitted (not sent as "") when the restaurant
      // didn't set a window, since there's nothing to clear on a create.
      starts_at?: string;
      ends_at?: string;
      image?: File;
    },
  ) => {
    const form = new FormData();
    form.append("name", data.name);
    form.append("price", data.price);
    form.append("items", JSON.stringify(data.items));
    if (data.starts_at) form.append("starts_at", data.starts_at);
    if (data.ends_at) form.append("ends_at", data.ends_at);
    if (data.image) form.append("image", data.image);
    return request<Bundle>(token, "/api/dashboard/bundles/", { method: "POST", body: form });
  },

  updateBundle: (
    token: string,
    id: number,
    changes: {
      name?: string;
      price?: string;
      is_available?: boolean;
      items?: { menu_item_id: number; quantity: number }[];
      // null explicitly clears an existing window (sent as "" — the
      // backend's DashboardBundleWriteSerializer.to_internal_value treats
      // an empty string as "clear this side", since a key genuinely
      // absent from the request already means "leave unchanged" under
      // partial=True). undefined means "don't touch this field at all."
      starts_at?: string | null;
      ends_at?: string | null;
      image?: File;
    },
  ) => {
    const form = new FormData();
    if (changes.name !== undefined) form.append("name", changes.name);
    if (changes.price !== undefined) form.append("price", changes.price);
    if (changes.is_available !== undefined) form.append("is_available", String(changes.is_available));
    if (changes.items !== undefined) form.append("items", JSON.stringify(changes.items));
    if (changes.starts_at !== undefined) form.append("starts_at", changes.starts_at ?? "");
    if (changes.ends_at !== undefined) form.append("ends_at", changes.ends_at ?? "");
    if (changes.image) form.append("image", changes.image);
    return request<Bundle>(token, `/api/dashboard/bundles/${id}/`, { method: "PATCH", body: form });
  },

  deleteBundle: (token: string, id: number) => request<void>(token, `/api/dashboard/bundles/${id}/`, { method: "DELETE" }),

  listDrivers: (token: string) => request<Driver[]>(token, "/api/dashboard/drivers/"),

  // The only two responses that ever carry a driver's login link — tokens
  // are stored hashed server-side, so the roster can't show them again.
  createDriver: (token: string, data: { name: string }) =>
    request<DriverWithLink>(token, "/api/dashboard/drivers/", { method: "POST", body: JSON.stringify(data) }),

  regenerateDriverLink: (token: string, id: number) =>
    request<DriverWithLink>(token, `/api/dashboard/drivers/${id}/regenerate-link/`, { method: "POST" }),

  updateDriver: (token: string, id: number, changes: Partial<{ name: string; is_active: boolean }>) =>
    request<Driver>(token, `/api/dashboard/drivers/${id}/`, { method: "PATCH", body: JSON.stringify(changes) }),

  deleteDriver: (token: string, id: number) => request<void>(token, `/api/dashboard/drivers/${id}/`, { method: "DELETE" }),

  // Assignment doesn't change order status (see CLAUDE.md's Driver flow) —
  // both still just return the updated Order, same as the accept/refuse/
  // out-for-delivery actions above.
  assignOrder: (token: string, orderId: number, driverId: number) =>
    request<Order>(token, `/api/orders/${orderId}/assign/`, {
      method: "POST",
      body: JSON.stringify({ driver_id: driverId }),
    }),

  unassignOrder: (token: string, orderId: number) =>
    request<Order>(token, `/api/orders/${orderId}/unassign/`, { method: "POST" }),

  // Batch — returns every order that was just moved to out_for_delivery,
  // not a single order, unlike every other action above.
  dispatchDriver: (token: string, driverId: number) =>
    request<Order[]>(token, `/api/dashboard/drivers/${driverId}/dispatch/`, { method: "POST" }),

  // Missed-order escalation — see EscalationContext and ManageScreen's
  // alert-phone section. Empty alert_phone = SMS escalation off.
  getAlertSettings: (token: string) => request<AlertSettings>(token, "/api/dashboard/alert-settings/"),
  updateAlertPhone: (token: string, alertPhone: string) =>
    request<AlertSettings>(token, "/api/dashboard/alert-settings/", {
      method: "PATCH",
      body: JSON.stringify({ alert_phone: alertPhone }),
    }),

  // Recurring delivery slots (Manage tab). PATCH is partial, same as every
  // other Manage resource.
  listSlots: (token: string) => request<DeliverySlot[]>(token, "/api/dashboard/slots/"),

  createSlot: (token: string, data: { time: string; cutoff_minutes: number }) =>
    request<DeliverySlot>(token, "/api/dashboard/slots/", { method: "POST", body: JSON.stringify(data) }),

  updateSlot: (token: string, id: number, changes: Partial<{ time: string; cutoff_minutes: number; is_active: boolean }>) =>
    request<DeliverySlot>(token, `/api/dashboard/slots/${id}/`, { method: "PATCH", body: JSON.stringify(changes) }),

  deleteSlot: (token: string, id: number) => request<void>(token, `/api/dashboard/slots/${id}/`, { method: "DELETE" }),

  // Stripe Connect (Manage tab "Online payments"). Always the
  // authenticated restaurant's own account — no id in any of these.
  getOnlinePayments: (token: string) => request<OnlinePaymentsStatus>(token, "/api/dashboard/payments/"),
  refreshOnlinePayments: (token: string) =>
    request<OnlinePaymentsStatus>(token, "/api/dashboard/payments/refresh/", { method: "POST" }),
  createOnboardingLink: (token: string) =>
    request<{ url: string }>(token, "/api/dashboard/payments/onboarding-link/", { method: "POST" }),
  createStripeLoginLink: (token: string) =>
    request<{ url: string }>(token, "/api/dashboard/payments/login-link/", { method: "POST" }),
};
