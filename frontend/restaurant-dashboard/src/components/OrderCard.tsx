import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Order } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { useEscalation } from "../context/EscalationContext";
import { Button, Card, StatusChip } from "./ui";
import { PaymentIndicator } from "./PaymentIndicator";
import { formatSlot } from "../lib/slotTime";
import { PrepTimeAccept, ReadyTimeStrip } from "./PrepTime";

export function OrderCard({ order, onUpdated, onRemoved }: { order: Order; onUpdated: (order: Order) => void; onRemoved: (orderId: number) => void }) {
  const { auth } = useAuth();
  const { t } = useTranslation();
  // Missed-order escalation: read straight from the layout-level context
  // rather than threaded through QueueScreen/DraggableOrderCard as a prop —
  // only `placed` cards can ever be overdue, so this is a no-op elsewhere.
  const { overdueIds, serverNow } = useEscalation();
  const overdue = order.status === "placed" && overdueIds.has(order.id);
  const waitingSeconds = useWaitingSeconds(overdue ? order.placed_at : null, serverNow);
  const [refusing, setRefusing] = useState(false);
  const [reason, setReason] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!auth) return null;
  const token = auth.token;

  const runAction = async (action: () => Promise<Order>) => {
    setError(null);
    setLoading(true);
    try {
      const updated = await action();
      onUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("orderCard.genericError"));
    } finally {
      setLoading(false);
    }
  };

  const confirmRefuse = async () => {
    setError(null);
    setLoading(true);
    try {
      await api.refuseOrder(token, order.id, reason.trim());
      onRemoved(order.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("orderCard.genericError"));
      setLoading(false);
    }
  };

  // order.drop_point is null for a custom (geocoded, off the fixed college
  // list) drop-off — see CLAUDE.md's "Custom student location" section.
  // Falls back to the plain address; a richer treatment (map pin, etc.) is
  // Stage 2's job, not this card's.
  const dropOffLabel = order.drop_point
    ? order.drop_point.block_label
      ? t("orderCard.dropOffBlock", { college: order.drop_point.college_name, block: order.drop_point.block_label })
      : order.drop_point.college_name
    : (order.custom_address ?? t("orderCard.customLocation"));

  return (
    <Card className={`flex flex-col gap-2 ${overdue ? "animate-overdue-pulse" : ""}`} data-overdue={overdue || undefined}>
      {overdue && waitingSeconds !== null && (
        // Shiny Yellow = placed/pending (CLAUDE.md colour rules) — the
        // order is still pending, just for too long.
        <p role="alert" className="-mx-4 -mt-4 mb-1 rounded-t-card bg-shiny-yellow px-4 py-2 text-sm font-bold text-navy">
          {t("escalation.cardWaiting", { time: formatWaiting(waitingSeconds) })}
        </p>
      )}
      <div className="flex items-center justify-between gap-2">
        {/* text-lg, not the text-title scale step (22px) — these cards run
            3-up at ~320px wide, and Title-size headings collided with the
            two-word "OUT FOR DELIVERY" chip and wrapped. Density wins over
            using the biggest scale step here. */}
        <h3 className="text-lg font-bold text-navy">{t("orderCard.orderNumber", { number: order.order_number })}</h3>
        <div className="shrink-0">
          <StatusChip status={order.status} />
        </div>
      </div>

      {/* Scheduled (batched-slot) orders get an unmissable label — the
          kitchen must not cook a 19:00 order at 14:00. Navy-solid, not a
          semantic status colour (those are reserved for order state) and
          not Mobility Blue (reserved for the primary CTA / motion). */}
      {order.group && (
        <p className="self-start rounded-md bg-navy/8 px-2 py-1 text-sm font-semibold text-navy">
          {t("group.tag", { count: order.group.member_count })}
        </p>
      )}
            {order.scheduled_for && (
        <p className="self-start rounded-md bg-navy px-2 py-1 text-sm font-semibold text-white">
          {t("schedule.scheduledFor", { when: formatSlot(order.scheduled_for, t) })}
        </p>
      )}

      <PaymentIndicator order={order} />

      <p className="text-sm text-navy/60">
        {/* "pay X on delivery" only makes sense for cash/card — a "Paid in
            app" order's payment state is the PaymentIndicator above. */}
        {order.payment_method === "online"
          ? dropOffLabel
          : t("orderCard.dropOffAndPayment", { dropOff: dropOffLabel, method: t(`paymentMethod.${order.payment_method}`) })}
      </p>
      {/* Null for a student who hasn't set a name yet (see the backend's
          Student.name docstring) — falls back to phone-only, same as
          before this field existed, rather than an empty/placeholder
          name line. */}
      <a href={`tel:${order.student_phone_number}`} className="text-sm text-mobility-blue font-medium">
        {order.student_name ? `${order.student_name} · ${order.student_phone_number}` : order.student_phone_number}
      </a>

      <ul className="text-sm text-navy/80 space-y-1.5 mb-1">
        {order.items.map((item, i) => (
          <li key={i}>
            <div className="flex justify-between">
              <span>
                {item.quantity}&times;{" "}
                {/* Bundle lines are one sellable unit, not a detection layer
                    over their own constituents — kitchen needs to know
                    exactly what to prepare, so the [Bundle] tag plus the
                    constituent list below it make that grouping explicit
                    rather than the line just reading like a single dish. */}
                {item.is_bundle && <span className="text-navy/50 font-normal">[{t("orderCard.bundleLabel")}] </span>}
                {item.name}
                {/* Group order: whose food this is ("for Alex"), so the
                    kitchen can bag per person and the driver can hand
                    over the right bag. */}
                {item.contributor_name && (
                  <span className="text-navy/50 font-medium"> · {t("group.forPerson", { name: item.contributor_name })}</span>
                )}
              </span>
              <span className="text-navy/60">&euro;{item.price}</span>
            </div>
            {item.is_bundle && item.bundle_items_snapshot.length > 0 && (
              <ul className="mt-0.5 ms-4 text-xs text-navy/50 list-disc list-inside">
                {item.bundle_items_snapshot.map((constituent, ci) => (
                  <li key={ci}>
                    {constituent.quantity}&times; {constituent.name}
                  </li>
                ))}
              </ul>
            )}
            {/* Genuinely visible, not a muted footnote — kitchen staff need
                to catch "no onions" in a glance during a rush, not hunt for
                it. Bold full-opacity Navy on a tinted chip, not a semantic
                status color (those are reserved — see CLAUDE.md color
                rules), so this reads as "important" without borrowing
                meaning from placed/confirmed/refused. */}
            {item.notes && (
              <p className="mt-0.5 inline-block rounded-md bg-navy/8 px-2 py-1 text-sm font-semibold text-navy">{item.notes}</p>
            )}
          </li>
        ))}
      </ul>

      {/* Kitchen/order view needs to agree with what the student was
          actually charged/owes on delivery — same deal_title/discount_amount
          the student's own checkout/tracking screens show, not recomputed
          here (a deal could be edited or expire after this order was
          placed; the order already has its own frozen snapshot). Navy, not
          a semantic status color — same reasoning as the notes chip above. */}
      {parseFloat(order.discount_amount) > 0 && (
        <div className="flex justify-between text-sm font-medium text-navy bg-navy/8 rounded-md px-2 py-1.5 -mt-0.5 mb-1">
          <span>{order.deal_title}</span>
          <span>&minus;&euro;{order.discount_amount}</span>
        </div>
      )}

      {error && <p className="text-sm text-diversity-red">{error}</p>}

      {refusing ? (
        <div>
          <textarea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={t("orderCard.refuseReasonPlaceholder")}
            rows={2}
            className="w-full rounded-input border border-navy/15 px-3.5 py-2.5 text-sm mb-1 focus:outline-none focus:ring-2 focus:ring-diversity-red/40 focus:border-diversity-red/40"
          />
          {/* The quoted portion is deliberately NOT translated — it's a
              preview of the literal English message the backend actually
              appends and sends to the student (see apps/orders/views.py),
              regardless of the dashboard's own display language. Only the
              surrounding "Student will see:" framing is localized. */}
          <p className="text-xs text-navy/40 mb-3">
            {t("orderCard.studentWillSee", { message: `${reason.trim()} Please place a new order :)`.trim() })}
          </p>
          <div className="flex gap-2">
            <Button variant="secondary" fullWidth onClick={() => setRefusing(false)} disabled={loading}>
              {t("common.cancel")}
            </Button>
            <Button variant="danger" fullWidth onClick={confirmRefuse} disabled={loading}>
              {loading ? t("orderCard.refusing") : t("orderCard.confirmRefuse")}
            </Button>
          </div>
        </div>
      ) : order.status === "placed" ? (
        // Prep time & estimated arrival: tapping a time *is* Accept.
        <div className="flex flex-col gap-2">
          <PrepTimeAccept
            token={token}
            disabled={loading}
            loading={loading}
            onAccept={(minutes) => runAction(() => api.acceptOrder(token, order.id, minutes))}
          />
          <Button variant="danger" fullWidth onClick={() => setRefusing(true)} disabled={loading}>
            {t("orderCard.refuse")}
          </Button>
        </div>
      ) : order.status === "confirmed" ? (
        <div className="flex flex-col gap-2">
          <ReadyTimeStrip order={order} token={token} onUpdated={onUpdated} />
          <Button variant="primary" fullWidth onClick={() => runAction(() => api.outForDelivery(token, order.id))} disabled={loading}>
            {loading ? t("orderCard.updating") : t("common.outForDelivery")}
          </Button>
        </div>
      ) : (
        <p className="text-sm text-center text-navy/40 py-1">{t("orderCard.noFurtherAction")}</p>
      )}
    </Card>
  );
}

// m:ss — tabular, language-neutral, and unambiguous in RTL too (wrapped
// in an LTR isolate by the browser since it's pure digits/colon).
function formatWaiting(totalSeconds: number) {
  const m = Math.floor(totalSeconds / 60);
  const s = totalSeconds % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

/** Live "seconds since placed" — ticks only while `placedAt` is non-null
 *  (i.e. only on overdue cards), so ordinary cards never re-render per second. */
function useWaitingSeconds(placedAt: string | null, serverNow: () => number) {
  const compute = () => (placedAt ? Math.max(0, Math.floor((serverNow() - new Date(placedAt).getTime()) / 1000)) : null);
  const [seconds, setSeconds] = useState(compute);
  useEffect(() => {
    setSeconds(compute());
    if (!placedAt) return;
    const interval = setInterval(() => setSeconds(compute()), 1000);
    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [placedAt]);
  return seconds;
}
