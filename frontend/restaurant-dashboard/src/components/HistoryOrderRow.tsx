import { useState } from "react";
import { useTranslation } from "react-i18next";
import type { Order } from "../lib/types";
import { Card, StatusChip } from "./ui";
import { PaymentIndicator } from "./PaymentIndicator";
import type { OrderFeedbackSummary } from "../lib/feedback";

const dateFormatter = new Intl.DateTimeFormat(undefined, {
  month: "short",
  day: "numeric",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

function itemsSummary(order: Order): string {
  return order.items.map((item) => `${item.quantity}× ${item.name}`).join(", ");
}

// Collapsed by default — number/student/items-summary/status/driver/date is
// enough to identify an order at a glance in a long history list; the full
// item list, drop-off, decline message, and discount are one tap away
// rather than always rendered, keeping the list itself scannable. No new
// modal/sheet component needed — an inline expand matches this dashboard's
// existing density-first forms (DealForm/BundleForm also render inline,
// never in an overlay).
export function HistoryOrderRow({ order, feedback }: { order: Order; feedback?: OrderFeedbackSummary }) {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);

  // order.drop_point is null for a custom (geocoded, off the fixed college
  // list) drop-off — see CLAUDE.md's "Custom student location" section.
  const dropOffLabel = order.drop_point
    ? order.drop_point.block_label
      ? t("orderCard.dropOffBlock", { college: order.drop_point.college_name, block: order.drop_point.block_label })
      : order.drop_point.college_name
    : (order.custom_address ?? t("orderCard.customLocation"));

  // Null for a student who hasn't set a name yet — see the backend's
  // Student.name docstring. Falls back to phone-only, same pattern as
  // OrderCard's own treatment.
  const studentLabel = order.student_name ? `${order.student_name} · ${order.student_phone_number}` : order.student_phone_number;

  return (
    <Card className="flex flex-col gap-2">
      <button type="button" onClick={() => setExpanded((e) => !e)} className="flex items-start justify-between gap-3 text-start">
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <p className="text-base font-bold text-navy">{t("orderCard.orderNumber", { number: order.order_number })}</p>
            <StatusChip status={order.status} />
            <PaymentIndicator order={order} compact />
          </div>
          <p className="text-sm text-navy/70 truncate">{studentLabel}</p>
          <p className="text-sm text-navy/50 truncate">{itemsSummary(order)}</p>
          {feedback && (feedback.rating || feedback.problem) && <FeedbackLine feedback={feedback} />}
        </div>
        <div className="text-end shrink-0">
          <p className="text-xs text-navy/40">{dateFormatter.format(new Date(order.placed_at))}</p>
          {order.driver_name && <p className="text-xs text-navy/50 mt-1">{t("history.driver", { name: order.driver_name })}</p>}
        </div>
      </button>

      {expanded && (
        <div className="border-t border-navy/10 pt-2 text-sm text-navy/70 space-y-1.5">
          <p>
            {dropOffLabel} · {t(`paymentMethod.${order.payment_method}`)}
            {order.source === "wa" && <span className="text-navy/50"> · {t("payment.source_wa")}</span>}
          </p>
          <ul className="space-y-0.5">
            {order.items.map((item, i) => (
              <li key={i}>
                {item.quantity}&times;{" "}
                {item.is_bundle && <span className="text-navy/50">[{t("orderCard.bundleLabel")}] </span>}
                {item.name}
                {item.notes && <span className="italic text-navy/50"> ({item.notes})</span>}
              </li>
            ))}
          </ul>
          {parseFloat(order.discount_amount) > 0 && (
            <p className="font-medium text-navy">
              {order.deal_title} &minus;&euro;{order.discount_amount}
            </p>
          )}
          {/* Only meaningful when refused — the exact composed message the
              student actually saw (see apps/orders/views.RefuseOrderView),
              useful here so a restaurant can double-check what was sent. */}
          {order.status === "refused" && order.decline_message && (
            <p className="text-diversity-red">{t("history.declineMessage", { message: order.decline_message })}</p>
          )}
        </div>
      )}
    </Card>
  );
}

// Order rating (👍/👎 + tags) and reported-problem category. Neutral Navy
// styling on purpose — red/green stay reserved for order states.
function FeedbackLine({ feedback }: { feedback: OrderFeedbackSummary }) {
  const { t } = useTranslation();
  const { rating, problem } = feedback;
  return (
    <p className="text-sm text-navy/70 flex flex-wrap items-center gap-x-3 gap-y-1 mt-0.5">
      {rating && (
        <span>
          <span role="img" aria-label={t(rating.value === "up" ? "feedback.thumbsUp" : "feedback.thumbsDown")}>
            {rating.value === "up" ? "👍" : "👎"}
          </span>
          {rating.tags.length > 0 && <span className="text-navy/50"> {rating.tags.map((tag) => t(`feedback.tags.${tag}`)).join(", ")}</span>}
        </span>
      )}
      {problem && (
        <span className="rounded-full border border-navy/20 px-2 py-0.5 text-xs font-medium text-navy">
          {t("feedback.problemReported", { category: t(`feedback.categories.${problem.category}`) })} · {t(`feedback.problemStatus.${problem.status}`)}
        </span>
      )}
    </p>
  );
}
