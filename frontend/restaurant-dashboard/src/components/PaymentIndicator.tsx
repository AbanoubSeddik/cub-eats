import { useTranslation } from "react-i18next";
import type { Order } from "../lib/types";

// Online-payment state of an order, for the Queue card and History row.
// Renders nothing for an ordinary cash/card order (the payment method is
// already in the card's drop-off line).
//
// Colour calls (CLAUDE.md colour rules):
// - PAID is Navy-solid, deliberately NOT Healthy Green: green is reserved
//   for the confirmed/out_for_delivery/delivered order states, and a green
//   badge here would read as an order status.
// - A failed capture is Diversity Red: it's the one payment state that
//   needs immediate, destructive-level attention (the restaurant must
//   collect the money at the door or lose it), which is what red is for.
export function PaymentIndicator({ order, compact = false }: { order: Order; compact?: boolean }) {
  const { t } = useTranslation();
  if (order.payment_method !== "online") return null;

  if (order.payment_status === "capture_review") {
    return (
      <p role="alert" className={`rounded-md bg-diversity-red text-white font-bold ${compact ? "px-2 py-0.5 text-xs" : "px-3 py-2 text-sm"}`}>
        {t("payment.captureReview", { amount: order.amount_to_collect })}
      </p>
    );
  }
  if (order.payment_status === "capture_failed") {
    return (
      <p role="alert" className={`rounded-md bg-diversity-red text-white font-bold ${compact ? "px-2 py-0.5 text-xs" : "px-3 py-2 text-sm"}`}>
        {t("payment.captureFailed", { amount: order.amount_to_collect })}
      </p>
    );
  }
  if (order.payment_status === "captured") {
    return (
      <p className={`self-start inline-flex items-center gap-2 rounded-md bg-navy text-white ${compact ? "px-2 py-0.5 text-xs" : "px-2 py-1 text-sm"}`}>
        <span className="font-extrabold tracking-wide">{t("payment.paid")}</span>
        {!compact && <span className="font-medium opacity-80">{t("payment.paidHint")}</span>}
      </p>
    );
  }
  if (order.payment_status === "authorized" || order.payment_status === "capture_pending") {
    return <p className={`self-start rounded-md bg-navy/8 px-2 py-1 font-semibold text-navy ${compact ? "text-xs" : "text-sm"}`}>{t("payment.processing")}</p>;
  }
  return null;
}
