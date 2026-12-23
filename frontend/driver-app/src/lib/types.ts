export interface DropPoint {
  id: number;
  college_id: number;
  college_name: string;
  college_primary_color: string;
  block_label: string | null;
  lat: string;
  lng: string;
}

export interface OrderItem {
  name: string;
  price: string;
  quantity: number;
  notes: string | null;
  // Group orders: who in the group this line is for ("" for a solo order).
  contributor_name?: string;
}

// "online" = paid in the student app (Stripe). The driver collects nothing
// for it, unless the online capture failed (payment_status
// "capture_failed"), when amount_to_collect is the food again.
export type PaymentMethod = "cash" | "card" | "online";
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

// The driver app only ever receives orders in one of these two statuses —
// out_for_delivery (currently assigned/active) or delivered (the response
// to a mark-delivered call, or a live WS push confirming a removal) — the
// backend already scopes GET /api/driver/orders/ to out_for_delivery only.
export type OrderStatus = "out_for_delivery" | "delivered";

export interface Order {
  id: number;
  order_number: string;
  status: OrderStatus;
  payment_method: PaymentMethod;
  payment_status: PaymentStatus;
  // What to collect at the door, decimal string — "0.00" = paid in app.
  amount_to_collect: string;
  // null for a custom (geocoded, off the fixed college list) drop-off —
  // see CLAUDE.md's "Custom student location" section. Real college-
  // grouped/color-coded/block-sorted treatment for a custom drop-off is
  // Stage 2's job — this stage only guards against it, via
  // OrdersScreen.groupByCollege's synthetic "Custom locations" bucket.
  drop_point: DropPoint | null;
  custom_lat: string | null;
  custom_lng: string | null;
  custom_address: string | null;
  items: OrderItem[];
  student_phone_number: string;
  // Null for a student who hasn't set one yet — see the backend's
  // Student.name docstring.
  student_name: string | null;
  // Batched delivery slot time (null = ASAP) — see the backend's
  // DeliverySlot. Snapshotted at order time.
  scheduled_for: string | null;
  // Set for a group order (shared cart) — one payer, several people's food.
  group?: { member_count: number; host_name: string | null } | null;
  // Prep time & estimated arrival (backend apps/orders/eta.py).
  ready_at?: string | null;
  estimated_delivery_at?: string | null;
}

export interface WhoAmI {
  id: number;
  name: string;
}

// GET /api/driver/upcoming/ — assigned to this driver, accepted, not yet
// dispatched: when to come to the restaurant (prep time & estimated
// arrival). Deliberately minimal — no phone/address/items until dispatch.
export interface UpcomingPickup {
  id: number;
  order_number: string;
  ready_at: string | null;
  scheduled_for: string | null;
  drop_point: DropPoint | null;
  custom_address: string | null;
  item_count: number;
}
