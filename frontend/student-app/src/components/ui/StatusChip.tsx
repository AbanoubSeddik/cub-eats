import { Badge } from "./Badge";

// See CLAUDE.md order state machine.
export type OrderStatusValue = "placed" | "confirmed" | "out_for_delivery" | "delivered" | "refused" | "cancelled" | "expired";

// ok = it's happening / happened, wait = waiting on the restaurant,
// bad = the order didn't happen. Signal marks the one "moving" state.
const STATUS_CONFIG: Record<OrderStatusValue, { label: string; color: string }> = {
  placed: { label: "Waiting", color: "var(--color-wait)" },
  confirmed: { label: "Cooking", color: "var(--color-ok)" },
  out_for_delivery: { label: "On the way", color: "var(--color-signal-ink)" },
  delivered: { label: "Delivered", color: "var(--color-ok)" },
  refused: { label: "Declined", color: "var(--color-bad)" },
  cancelled: { label: "Cancelled", color: "var(--color-bad)" },
  expired: { label: "Timed out", color: "var(--color-bad)" },
};

export function StatusChip({ status }: { status: OrderStatusValue }) {
  const { label, color } = STATUS_CONFIG[status];
  return (
    <Badge color={color} dot>
      {label}
    </Badge>
  );
}
