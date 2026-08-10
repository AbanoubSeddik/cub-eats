import { Badge } from "./Badge";

// The 4 real order states (see CLAUDE.md order state machine — this is
// deliberately NOT the 5-state placed/confirmed/preparing/out_for_delivery/
// delivered version; "preparing" and "delivered" aren't built yet).
export type OrderStatusValue = "placed" | "confirmed" | "out_for_delivery" | "refused";

// Exact mapping from CLAUDE.md's color usage rules: confirmed/
// out_for_delivery = green, refused = red, placed/pending = yellow.
const STATUS_CONFIG: Record<OrderStatusValue, { label: string; color: string }> = {
  placed: { label: "Placed", color: "var(--color-shiny-yellow)" },
  confirmed: { label: "Confirmed", color: "var(--color-healthy-green)" },
  out_for_delivery: { label: "Out for delivery", color: "var(--color-healthy-green)" },
  refused: { label: "Refused", color: "var(--color-diversity-red)" },
};

export function StatusChip({ status }: { status: OrderStatusValue }) {
  const { label, color } = STATUS_CONFIG[status];
  return <Badge color={color}>{label}</Badge>;
}
