export interface DropPoint {
  id: number;
  block_label: string | null;
  lat: string;
  lng: string;
}

export interface College {
  id: number;
  name: string;
  mascot: string;
  primary_color: string;
  secondary_color: string | null;
  drop_points: DropPoint[];
}

export interface RestaurantSummary {
  id: number;
  name: string;
  image_url: string | null;
  is_active: boolean;
}

export interface MenuItem {
  id: number;
  name: string;
  price: string;
  is_available: boolean;
  image_url: string | null;
  // Optional menu structure (menu data work — may be absent on older
  // servers): section heading, one-line description, order within section.
  category?: string | null;
  description?: string | null;
  sort_order?: number | null;
}

export type DiscountType = "percentage" | "flat";

export interface ActiveDeal {
  id: number;
  title: string;
  discount_type: DiscountType;
  discount_value: string;
  ends_at: string;
}

export interface BundleItem {
  menu_item_id: number;
  name: string;
  price: string;
  quantity: number;
}

// A fixed-price combo of the restaurant's own menu items (e.g. "Burger +
// Fries + Drink — €8") — one sellable unit, not a detection layer over
// individually-added items (see CartContext's BundleCartLine).
export interface Bundle {
  id: number;
  name: string;
  price: string;
  is_available: boolean;
  image_url: string | null;
  items: BundleItem[];
}

export interface RestaurantMenu {
  id: number;
  name: string;
  // Short blurb set by the restaurant (self-service onboarding); "" if none.
  description?: string;
  image_url: string | null;
  is_active: boolean;
  // Whether "Pay now in the app" can be offered (the restaurant's Stripe
  // account can take charges). A hint — the server re-checks it.
  accepts_online_payment: boolean;
  menu_items: MenuItem[];
  bundles: Bundle[];
  active_deal: ActiveDeal | null;
}

// "online" = paid in the app (food + service fee, Stripe Connect — the
// food money goes straight to the restaurant). cash/card = on delivery.
export type PaymentMethod = "cash" | "card" | "online";

// Lifecycle of what was authorized online (see the backend's
// PaymentStatus): authorized at checkout, captured when the restaurant
// accepts, released ("cancelled") if it never does.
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

export type OrderStatus = "placed" | "confirmed" | "out_for_delivery" | "delivered" | "refused" | "cancelled" | "expired";

export type RefundStatus = "not_applicable" | "pending" | "succeeded" | "failed";

export interface OrderItem {
  name: string;
  price: string;
  quantity: number;
  notes: string | null;
  is_bundle: boolean;
  bundle_items_snapshot: { name: string; quantity: number }[];
}

export interface OrderDropPoint {
  id: number;
  college_name: string;
  block_label: string | null;
  lat: string;
  lng: string;
}

export interface Order {
  id: number;
  order_number: string;
  restaurant_id: number;
  // Exactly one of drop_point or custom_lat/custom_lng is ever set — a
  // custom (geocoded, off the fixed college list) drop-off has drop_point
  // null instead (see CLAUDE.md's "Custom student location" section).
  drop_point: OrderDropPoint | null;
  custom_lat: string | null;
  custom_lng: string | null;
  custom_address: string | null;
  status: OrderStatus;
  payment_method: PaymentMethod;
  service_fee_amount: string;
  refund_status: RefundStatus;
  payment_status: PaymentStatus;
  // What was authorized/charged online (the fee, or food + fee for
  // "online"); null when nothing was (credit-covered).
  online_amount: string | null;
  // The restaurant's refusal reason + the fixed "Please place a new
  // order :)" append (see RefuseOrderView) — empty string for every
  // non-refused order.
  decline_message: string;
  deal_title: string;
  discount_amount: string;
  items: OrderItem[];
  // Batched delivery slot occurrence the student picked (null = ASAP) —
  // snapshotted at order time, see the backend's Order.scheduled_for.
  scheduled_for: string | null;
  // True if this order came from a group order (shared cart) — the public
  // order endpoint deliberately doesn't say who was in the group.
  is_group_order: boolean;
  // Prep time & estimated arrival (backend apps/orders/eta.py): the
  // kitchen's ready time (set when the restaurant accepts, may move with
  // "+10 min" / "Ready now") and the derived arrival estimate. Null until
  // accepted.
  ready_at: string | null;
  estimated_delivery_at: string | null;
  placed_at: string;
  confirmed_at: string | null;
  out_for_delivery_at: string | null;
  delivered_at: string | null;
  refused_at: string | null;
  cancelled_at: string | null;
  expired_at: string | null;
}

export interface OrderHistoryItem {
  menu_item_id: number | null;
  bundle_id: number | null;
  name: string;
  price: string;
  quantity: number;
  notes: string | null;
  is_bundle: boolean;
  bundle_items_snapshot: { name: string; quantity: number }[];
}

/** DRF page-number pagination envelope (GET /api/orders/mine/ — see
 * apps/core/pagination.HistoryPagination). `next` is only used as an
 * "is there another page" flag; pages are requested by number. */
export interface Paginated<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface OrderHistoryEntry {
  id: number;
  order_number: string;
  restaurant_id: number;
  restaurant_name: string;
  restaurant_image_url: string | null;
  restaurant_is_active: boolean;
  drop_point: OrderDropPoint | null;
  custom_address: string | null;
  status: OrderStatus;
  payment_method: PaymentMethod;
  service_fee_amount: string;
  deal_title: string;
  discount_amount: string;
  items: OrderHistoryItem[];
  placed_at: string;
}

export interface CreatePaymentIntentResponse {
  payment_intent_id: string;
  client_secret: string;
  // Cents, computed server-side: the service fee, or food net + fee for pay_now.
  amount: number;
  service_fee: number;
  food_net: number | null;
  currency: string;
  publishable_key: string;
}

export type PaymentMode = "service_fee" | "pay_now";

export interface PaymentConfigResponse {
  amount: number;
  currency: string;
  credit_available: boolean;
  amount_due: number;
}

export interface OtpVerifyResponse {
  token: string;
  student_id: number;
  phone_number: string;
  // Null for a brand-new student, or an existing one who never set one —
  // OtpLogin shows a name step right after this response if it's still
  // empty.
  name: string | null;
  referral_applied: boolean;
  referral_error: string | null;
}

export interface StudentProfile {
  phone_number: string;
  name: string | null;
  referral_code: string;
  free_service_fee_credits: number;
  order_status_notifications: boolean;
  promotional_notifications: boolean;
}

export interface StudentProfileUpdate {
  name?: string;
  order_status_notifications?: boolean;
  promotional_notifications?: boolean;
}

export interface PushConfigResponse {
  public_key: string;
}

// GET /api/restaurants/by-slug/<slug>/ — resolves a restaurant's public
// share link (/r/<slug>, posted in its WhatsApp group). Same public fields
// as RestaurantSummary plus the slug itself.
export interface RestaurantBySlug extends RestaurantSummary {
  slug: string;
}

// GET /api/students/me/stats/ — see apps/orders/stats.py. Delivered orders
// only; money fields are decimal strings (same as every price in this API).
// Shaped to be reused as-is by a future year-end "CUB Eats Wrapped".
export type StatsPeriod = { kind: "year"; year: number } | { kind: "all"; year: null };

export interface StudentStats {
  period: StatsPeriod;
  delivered_orders: number;
  spent: { food_net: string; service_fees: string; total: string; currency: string };
  favourite_restaurant: { id: number; name: string; slug: string; orders: number } | null;
  top_dishes: { name: string; quantity: number; orders: number }[];
  most_common_hour: { hour: number; orders: number } | null;
  // ISO weekday: 1 = Monday … 7 = Sunday
  most_common_weekday: { weekday: number; orders: number } | null;
  drop_offs: { kind: "college" | "custom"; label: string; color: string | null; orders: number }[];
  first_order_at: string | null;
  longest_weekly_streak: number;
}

// One concrete, currently-orderable occurrence of a restaurant's recurring
// delivery slot (GET /api/restaurants/<id>/slots/) — echoed back verbatim
// (slot_id + scheduled_for) at checkout, where the server re-validates it.
export interface SlotOccurrence {
  slot_id: number;
  scheduled_for: string;
  cutoff_at: string;
}

// ---- Group orders (shared cart) — see the backend's apps/groups ----------

export type GroupStatus = "open" | "locked" | "checked_out" | "cancelled" | "expired";

export interface GroupMember {
  id: number;
  // Student.name, or "Friend N" for someone who hasn't set one — never a
  // phone number.
  display_name: string;
  is_host: boolean;
}

export interface GroupLine {
  id: number;
  member_id: number;
  kind: "menu_item" | "bundle";
  menu_item_id: number | null;
  bundle_id: number | null;
  name: string;
  unit_price: string;
  quantity: number;
  line_total: string;
  notes: string;
  bundle_items: { name: string; quantity: number }[];
  // False once the restaurant made it unavailable — checkout would reject it.
  available: boolean;
}

export interface GroupSubtotal {
  member_id: number;
  display_name: string;
  item_count: number;
  amount: string;
}

export interface GroupState {
  code: string;
  status: GroupStatus;
  is_member: true;
  restaurant: { id: number; name: string; is_active: boolean; image_url: string | null };
  drop_point: OrderDropPoint | null;
  custom_lat: string | null;
  custom_lng: string | null;
  custom_address: string | null;
  delivery_slot_id: number | null;
  scheduled_for: string | null;
  host_member_id: number | null;
  members: GroupMember[];
  max_members: number;
  lines: GroupLine[];
  subtotals: GroupSubtotal[];
  total: string;
  order_id: number | null;
  expires_at: string | null;
  // Viewer-specific — only on REST responses, never in WS broadcasts
  // (those are the same payload for everyone; keep the last known `me`).
  me?: { member_id: number; is_host: boolean };
}

export interface GroupPreview {
  code: string;
  status: GroupStatus;
  is_member: false;
  joinable: boolean;
  restaurant: { id: number; name: string };
  host_name: string | null;
  member_count: number;
  scheduled_for: string | null;
}
