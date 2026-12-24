import type { SlotOccurrence } from "./types";
import type { SlotChoicePayload } from "./api";

// Delivery slots are Europe/Berlin wall-clock times (see the backend's
// DeliverySlot) — formatting is pinned to that zone, not the device's, so
// "19:00" means campus time for everyone.
const ZONE = "Europe/Berlin";
const timeFmt = new Intl.DateTimeFormat("en-GB", { timeZone: ZONE, hour: "2-digit", minute: "2-digit" });
const dayFmt = new Intl.DateTimeFormat("en-CA", { timeZone: ZONE, year: "numeric", month: "2-digit", day: "2-digit" });

/** "Today 19:00" / "Tomorrow 12:30" (a short date beyond that — the
 * backend only ever offers today/tomorrow, but a page left open past
 * midnight can still be showing yesterday's). */
export function formatSlot(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  const time = timeFmt.format(date);
  const day = dayFmt.format(date);
  if (day === dayFmt.format(now)) return `Today ${time}`;
  if (day === dayFmt.format(new Date(now.getTime() + 86_400_000))) return `Tomorrow ${time}`;
  return `${new Intl.DateTimeFormat("en-GB", { timeZone: ZONE, weekday: "short", day: "numeric", month: "short" }).format(date)}, ${time}`;
}

/** null = ASAP. */
export type SlotChoice = SlotOccurrence | null;

export function slotPayload(choice: SlotChoice): SlotChoicePayload {
  return choice ? { delivery_slot_id: choice.slot_id, scheduled_for: choice.scheduled_for } : {};
}

export function sameOccurrence(a: SlotChoice, b: SlotChoice): boolean {
  return !!a && !!b && a.slot_id === b.slot_id && new Date(a.scheduled_for).getTime() === new Date(b.scheduled_for).getTime();
}
