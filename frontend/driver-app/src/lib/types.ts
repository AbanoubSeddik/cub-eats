export interface DropPoint {
  id: number;
  college_id: number;
  college_name: string;
  college_primary_color: string;
  block_label: string | null;
}

export interface OrderItem {
  name: string;
  price: string;
  quantity: number;
  notes: string | null;
}

export type PaymentMethod = "cash" | "card";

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
  drop_point: DropPoint;
  items: OrderItem[];
  student_phone_number: string;
}

export interface WhoAmI {
  id: number;
  name: string;
}
