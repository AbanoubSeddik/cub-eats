import { Badge } from "./Badge";

// See CLAUDE.md order state machine. cancelled/expired added alongside
// refused: all three are terminal, pre-confirmation exits (see
// OrderStatusScreen/services.py). delivered is the driver-flow's
// un-deferral of the state machine's original stop point.
export type OrderStatusValue = "placed" | "confirmed" | "out_for_delivery" | "delivered" | "refused" | "cancelled" | "expired";

// Exact mapping from CLAUDE.md's color usage rules: confirmed/
// out_for_delivery/delivered = green, refused/destructive = red,
// placed/pending = yellow. cancelled/expired are both "the order didn't
// happen" terminal negatives, same bucket as refused.
const STATUS_CONFIG: Record<OrderStatusValue, { label: string; color: string }> = {
  placed: { label: "Placed", color: "var(--color-shiny-yellow)" },
  confirmed: { label: "Confirmed", color: "var(--color-healthy-green)" },
  out_for_delivery: { label: "Out for delivery", color: "var(--color-healthy-green)" },
  delivered: { label: "Delivered", color: "var(--color-healthy-green)" },
  refused: { label: "Refused", color: "var(--color-diversity-red)" },
  cancelled: { label: "Cancelled", color: "var(--color-diversity-red)" },
  expired: { label: "Expired", color: "var(--color-diversity-red)" },
};

export function StatusChip({ status }: { status: OrderStatusValue }) {
  const { label, color } = STATUS_CONFIG[status];
  return <Badge color={color}>{label}</Badge>;
}
