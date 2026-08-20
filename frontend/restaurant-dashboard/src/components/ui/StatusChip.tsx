import { useTranslation } from "react-i18next";
import { Badge } from "./Badge";
import type { Order } from "../../lib/types";

// Same color mapping as the student app's StatusChip (CLAUDE.md color
// rules: confirmed/out_for_delivery = green, refused = red, placed =
// yellow) — labels are tuned to this app's own vocabulary instead
// ("New" for a just-placed order, matching CLAUDE.md's dashboard card
// spec, "New order" — the student app calls the same state "Placed").
// Labels themselves now live in the status.* translation keys — only the
// color mapping stays here.
const STATUS_COLOR: Record<Order["status"], string> = {
  placed: "var(--color-shiny-yellow)",
  confirmed: "var(--color-healthy-green)",
  out_for_delivery: "var(--color-healthy-green)",
  // Rarely render in practice — QueueScreen removes the card from view the
  // instant any of these arrive over WS (see TERMINAL_STATUSES) — but still
  // needed for type completeness and the brief moment before that removal.
  delivered: "var(--color-healthy-green)",
  refused: "var(--color-diversity-red)",
  cancelled: "var(--color-diversity-red)",
  expired: "var(--color-diversity-red)",
};

export function StatusChip({ status }: { status: Order["status"] }) {
  const { t } = useTranslation();
  return <Badge color={STATUS_COLOR[status]}>{t(`status.${status}`)}</Badge>;
}
