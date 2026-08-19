import { Badge } from "./Badge";
import type { Order } from "../../lib/types";

// Same color mapping as the student app's StatusChip (CLAUDE.md color
// rules: confirmed/out_for_delivery = green, refused = red, placed =
// yellow) — labels are tuned to this app's own vocabulary instead
// ("New" for a just-placed order, matching CLAUDE.md's dashboard card
// spec, "New order" — the student app calls the same state "Placed").
const STATUS_CONFIG: Record<Order["status"], { label: string; color: string }> = {
  placed: { label: "New", color: "var(--color-shiny-yellow)" },
  confirmed: { label: "Confirmed", color: "var(--color-healthy-green)" },
  out_for_delivery: { label: "Out for delivery", color: "var(--color-healthy-green)" },
  // Rarely render in practice — QueueScreen removes the card from view the
  // instant any of these arrive over WS (see TERMINAL_STATUSES) — but still
  // needed for type completeness and the brief moment before that removal.
  delivered: { label: "Delivered", color: "var(--color-healthy-green)" },
  refused: { label: "Refused", color: "var(--color-diversity-red)" },
  cancelled: { label: "Cancelled", color: "var(--color-diversity-red)" },
  expired: { label: "Expired", color: "var(--color-diversity-red)" },
};

export function StatusChip({ status }: { status: Order["status"] }) {
  const { label, color } = STATUS_CONFIG[status];
  return <Badge color={color}>{label}</Badge>;
}
