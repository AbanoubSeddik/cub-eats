export type OrderStatus = "placed" | "confirmed" | "out_for_delivery" | "delivered" | "refused" | "cancelled" | "expired";
// "online" = "Paid in app" (Stripe Connect — food money goes straight to
// the restaurant's connected account; see CLAUDE.md's "Online payment").
export type PaymentMethod = "cash" | "card" | "online";
// Lifecycle of whatever was charged online (service fee alone, or the full
// order for "online") — see the backend's PaymentStatus.
export type PaymentStatus =
  | "not_applicable"
  | "authorized"
  | "capture_pending"
  | "captured"
  | "capture_failed"
  // Captured at Stripe *after* a recorded failure (the door collection had
  // already been announced) — still collect at the door; CUB Eats refunds
  // the online charge. Treated like capture_failed in every UI.
  | "capture_review"
  | "cancel_pending"
  | "cancelled"
  | "cancel_failed";
export type RefundStatus = "not_applicable" | "pending" | "succeeded" | "failed";

export interface OrderItem {
  name: string;
  price: string;
  quantity: number;
  notes: string | null;
  is_bundle: boolean;
  bundle_items_snapshot: { name: string; quantity: number }[];
  // Group orders: who in the group added this line (snapshotted name,
  // "" for a solo order). Never a phone number.
  contributor_name?: string;
}

export interface OrderDropPoint {
  id: number;
  college_name: string;
  block_label: string | null;
}

// DRF page-number pagination envelope (GET /api/dashboard/orders/ — see
// apps/core/pagination.HistoryPagination). Pages are requested by number;
// `next` is only an "is there more" flag.
export interface Paginated<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface Order {
  id: number;
  order_number: string;
  restaurant_id: number;
  // null for a custom (geocoded, off the fixed college list) drop-off —
  // see CLAUDE.md's "Custom student location" section — custom_address is
  // the fallback label in that case.
  drop_point: OrderDropPoint | null;
  custom_address: string | null;
  status: OrderStatus;
  payment_method: PaymentMethod;
  service_fee_amount: string;
  refund_status: RefundStatus;
  payment_status: PaymentStatus;
  online_amount: string | null;
  // Food after the deal — what the restaurant is owed.
  food_net: string;
  // What the driver collects at the door: "0.00" for a paid-in-app order,
  // the food net again if its online capture failed.
  amount_to_collect: string;
  // Attribution, e.g. "wa" = arrived via the WhatsApp share link.
  source: string;
  // The composed "{restaurant's reason} Please place a new order :)"
  // message actually shown to the student on refusal — only meaningful
  // when status is "refused" (empty string otherwise). Useful in history's
  // detail view so a restaurant can see exactly what a student saw.
  decline_message: string;
  deal_title: string;
  discount_amount: string;
  items: OrderItem[];
  placed_at: string;
  confirmed_at: string | null;
  out_for_delivery_at: string | null;
  delivered_at: string | null;
  refused_at: string | null;
  cancelled_at: string | null;
  expired_at: string | null;
  student_phone_number: string;
  // Only on history rows (GET /api/dashboard/orders/): true when the order
  // is older than DASHBOARD_PHONE_VISIBLE_DAYS and the number above has
  // been masked server-side (privacy — see PRIVACY_NOTES.md).
  student_phone_masked?: boolean;
  // Null for a student who hasn't set one yet (existing students from
  // before this field existed, or one who skipped/hasn't reached the
  // signup name step) — see the backend's Student.name docstring.
  student_name: string | null;
  driver_id: number | null;
  driver_name: string | null;
  // Batched delivery slot (see the backend's DeliverySlot) — null = ASAP.
  // Snapshotted at order time, so it never moves if the slot is edited.
  scheduled_for: string | null;
  // Set when the order came from a group order (shared cart): one payer
  // (the student on this order), several contributors on the lines.
  group?: { member_count: number; host_name: string | null } | null;
  // Prep time & estimated arrival (backend apps/orders/eta.py): when the
  // kitchen said it'd be ready (set on accept, moved by "+10 min" / "Ready
  // now") and the derived arrival estimate. Null until accepted.
  ready_at: string | null;
  estimated_delivery_at: string | null;
}

export interface OnlinePaymentsStatus {
  connected: boolean;
  charges_enabled: boolean;
  payouts_enabled: boolean;
  details_submitted: boolean;
  accepts_online_payment: boolean;
  updated_at: string | null;
}

export interface TopItem {
  name: string;
  quantity: number;
}

export interface TopItemsResponse {
  window_days: number;
  items: TopItem[];
}

export interface WhoAmI {
  id: number;
  name: string;
  is_active: boolean;
  // Public "Order on CUB Eats" link for the restaurant's WhatsApp group —
  // built server-side from STUDENT_APP_BASE_URL (never hardcoded here).
  slug: string;
  share_url: string;
  // Pre-selected prep time on the accept buttons (Manage → Prep time).
  default_prep_minutes: number;
}

export interface MenuItem {
  id: number;
  name: string;
  price: string;
  is_available: boolean;
  image_url: string | null;
  // Menu structure from the restaurant's printed menu (see CLAUDE.md
  // "Real menus"); optional so older payloads still type-check.
  category?: string;
  description?: string;
  sort_order?: number;
}

export type DiscountType = "percentage" | "flat";

export interface Deal {
  id: number;
  title: string;
  discount_type: DiscountType;
  discount_value: string;
  starts_at: string;
  ends_at: string;
}

// Driver tokens are stored hashed server-side, so the roster never
// carries one — a login link only exists in the create/regenerate
// responses below, and is shown to staff exactly once.
export interface Driver {
  id: number;
  name: string;
  is_active: boolean;
}

// POST /api/dashboard/drivers/ and POST /api/dashboard/drivers/<id>/regenerate-link/.
export interface DriverWithLink extends Driver {
  token: string;
  login_url: string;
}

// POST /api/dashboard/regenerate-link/ — this restaurant's own new link.
export interface DashboardLinkResponse {
  token: string;
  login_url: string;
}

export interface BundleItem {
  menu_item_id: number;
  name: string;
  price: string;
  quantity: number;
}

export interface Bundle {
  id: number;
  name: string;
  price: string;
  is_available: boolean;
  // Both set together or both null — see the backend's models.Bundle
  // docstring. Null means no time-limited visibility window at all.
  starts_at: string | null;
  ends_at: string | null;
  image_url: string | null;
  items: BundleItem[];
}

// GET/PATCH /api/dashboard/alert-settings/ — missed-order escalation (see
// CLAUDE.md). Only alert_phone is writable; the thresholds are server
// config, and server_time lets the alarm correct for a skewed device clock.
export interface AlertSettings {
  alert_phone: string;
  escalation_alarm_seconds: number;
  escalation_sms_seconds: number;
  server_time: string;
}

// GET /api/dashboard/report/daily/ — see apps/orders/reports.py for every
// scope decision behind these numbers. Money is always a decimal string
// (e.g. "12.50"), same as every other price this dashboard renders.
// `method` is deliberately a plain string, not the PaymentMethod union:
// the report is data-driven over whatever methods the backend knows, so a
// newly added method (e.g. online "paid in app") renders without a
// frontend type change.
export interface ReportPaymentMethod {
  method: string;
  label: string;
  collected_on_delivery: boolean;
  orders: number;
  gross: string;
  discounts: string;
  net: string;
}

export interface ReportDriver {
  driver_id: number | null;
  name: string | null;
  deliveries: number;
  net: string;
  cash_to_collect: string;
  by_method: { method: string; orders: number; net: string }[];
}

export interface ReportDurationStats {
  orders: number;
  avg_seconds: number | null;
  max_seconds: number | null;
}

export interface DailyReport {
  date: string;
  timezone: string;
  is_today: boolean;
  orders: { delivered: number; refused: number; cancelled: number; expired: number; in_progress: number; total: number };
  money: { gross: string; discounts: string; net: string };
  payment_methods: ReportPaymentMethod[];
  drivers: ReportDriver[];
  service: { placed_to_confirmed: ReportDurationStats; confirmed_to_delivered: ReportDurationStats };
}

// A restaurant's recurring daily delivery time (local Europe/Berlin
// wall-clock "HH:MM"), with an order cutoff before it.
export interface DeliverySlot {
  id: number;
  time: string;
  cutoff_minutes: number;
  is_active: boolean;
}
