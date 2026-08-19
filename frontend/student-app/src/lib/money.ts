import type { ActiveDeal } from "./types";

export function formatCents(cents: number): string {
  return (cents / 100).toFixed(2);
}

/** Mirrors the backend's Deal.compute_discount exactly (percentage of the
 * food subtotal, or a flat EUR amount, capped at the subtotal so a
 * discount can never exceed the order itself) — this is a client-side
 * *preview* only, purely for display before the order is placed. The
 * authoritative amount is always recomputed and snapshotted server-side in
 * place_order(), same "never trust the client" posture as everywhere else
 * money is involved in this app; it's safe to compute here purely because
 * food payment itself is cash/card at delivery, never processed by the
 * platform. */
export function computeDiscountCents(subtotalCents: number, deal: Pick<ActiveDeal, "discount_type" | "discount_value">): number {
  const raw =
    deal.discount_type === "percentage"
      ? Math.round((subtotalCents * parseFloat(deal.discount_value)) / 100)
      : Math.round(parseFloat(deal.discount_value) * 100);
  return Math.min(raw, subtotalCents);
}
