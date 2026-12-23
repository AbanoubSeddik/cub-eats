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
  image_url: string | null;
  is_active: boolean;
  menu_items: MenuItem[];
  bundles: Bundle[];
  active_deal: ActiveDeal | null;
}

export type PaymentMethod = "cash" | "card";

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
  // The restaurant's refusal reason + the fixed "Please place a new
  // order :)" append (see RefuseOrderView) — empty string for every
  // non-refused order.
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
  client_secret: string;
  amount: number;
  currency: string;
  publishable_key: string;
}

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
