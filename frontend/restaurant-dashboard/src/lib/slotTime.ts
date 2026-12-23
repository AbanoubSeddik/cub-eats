// Delivery-slot display helpers. Slots are Europe/Berlin wall-clock times
// (see the backend's DeliverySlot), so formatting is pinned to that zone —
// not the browser's — so "19:00" reads the same on any staff device.
const ZONE = "Europe/Berlin";

const timeFmt = new Intl.DateTimeFormat("en-GB", { timeZone: ZONE, hour: "2-digit", minute: "2-digit" });
const dayFmt = new Intl.DateTimeFormat("en-CA", { timeZone: ZONE, year: "numeric", month: "2-digit", day: "2-digit" });

function berlinDay(date: Date): string {
  return dayFmt.format(date);
}

type T = (key: string, options?: Record<string, unknown>) => string;

/** "Today 19:00" / "Tomorrow 12:30" (or a short date beyond that, which a
 * slot can't actually be — the backend only offers today/tomorrow — but a
 * long-running dashboard tab past midnight could still show yesterday's). */
export function formatSlot(iso: string, t: T, now: Date = new Date()): string {
  const date = new Date(iso);
  const time = timeFmt.format(date);
  const day = berlinDay(date);
  if (day === berlinDay(now)) return t("schedule.today", { time });
  const tomorrow = new Date(now.getTime() + 24 * 60 * 60 * 1000);
  if (day === berlinDay(tomorrow)) return t("schedule.tomorrow", { time });
  return `${day.slice(5)} ${time}`;
}

export interface SlotGroup<O> {
  /** null = ASAP */
  scheduledFor: string | null;
  orders: O[];
}

/** Groups orders into ASAP first (in their existing order), then one group
 * per distinct scheduled slot time, soonest first — a kitchen batches by
 * slot, so the queue reads in the order things actually need cooking. */
export function groupBySlot<O extends { scheduled_for: string | null }>(orders: O[]): SlotGroup<O>[] {
  const asap = orders.filter((o) => !o.scheduled_for);
  const bySlot = new Map<string, O[]>();
  for (const order of orders) {
    if (!order.scheduled_for) continue;
    const key = new Date(order.scheduled_for).toISOString();
    bySlot.set(key, [...(bySlot.get(key) ?? []), order]);
  }
  const groups: SlotGroup<O>[] = asap.length ? [{ scheduledFor: null, orders: asap }] : [];
  for (const key of [...bySlot.keys()].sort()) groups.push({ scheduledFor: key, orders: bySlot.get(key)! });
  return groups;
}
