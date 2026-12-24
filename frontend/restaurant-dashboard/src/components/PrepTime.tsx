import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Order } from "../lib/types";
import { useEscalation } from "../context/EscalationContext";
import { PREP_CHOICES, formatClock, rememberPrepChoice, useNow, usePreferredPrep } from "../lib/prepTime";

/** Accept = pick a prep time. One tap on a time accepts the order with
 *  it (no second confirm — accepting stays a single fast action); the
 *  pre-selected button is this device's last choice, else the
 *  restaurant's default. Plain <button>s, so Tab/Enter/Space work. */
export function PrepTimeAccept({
  token,
  disabled,
  loading,
  onAccept,
}: {
  token: string;
  disabled: boolean;
  loading: boolean;
  onAccept: (prepMinutes: number) => void;
}) {
  const { t } = useTranslation();
  const preferred = usePreferredPrep(token);
  const [chosen, setChosen] = useState<number | null>(null);
  const choices: number[] = PREP_CHOICES.includes(preferred as (typeof PREP_CHOICES)[number])
    ? [...PREP_CHOICES]
    : [...PREP_CHOICES, preferred].sort((a, b) => a - b);

  return (
    <div role="group" aria-label={t("prep.acceptGroup")}>
      <p className="text-label text-navy/50 mb-1.5">{loading ? t("orderCard.accepting") : t("prep.acceptReadyIn")}</p>
      <div className="grid grid-cols-3 gap-2">
        {choices.map((minutes) => {
          const isPreferred = minutes === preferred;
          // Mobility Blue only on the pre-selected one: it is this card's
          // primary CTA; the others are equal-weight alternatives.
          const style = isPreferred
            ? "bg-mobility-blue text-white hover:opacity-90"
            : "border border-navy/25 text-navy hover:bg-navy/5";
          return (
            <button
              key={minutes}
              type="button"
              disabled={disabled}
              aria-label={t("prep.acceptWith", { n: minutes })}
              aria-pressed={loading && chosen === minutes ? true : undefined}
              onClick={() => {
                setChosen(minutes);
                rememberPrepChoice(minutes);
                onAccept(minutes);
              }}
              className={`min-h-12 rounded-full px-2 text-base font-semibold tabular-nums transition-colors duration-150 disabled:opacity-40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-mobility-blue/50 ${style}`}
            >
              {t("prep.minutes", { n: minutes })}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/** Accepted card: "Ready 19:40 · in 12 min" countdown (Shiny Yellow once
 *  overdue — the order is still waiting on the kitchen; Diversity Red is
 *  reserved), arrival estimate, and "+10 min" / "Ready now". */
export function ReadyTimeStrip({ order, token, onUpdated }: { order: Order; token: string; onUpdated: (order: Order) => void }) {
  const { t } = useTranslation();
  const { serverNow } = useEscalation();
  useNow(!!order.ready_at, 15000);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!order.ready_at) return null;

  const remainingMin = Math.round((new Date(order.ready_at).getTime() - serverNow()) / 60000);
  const overdue = remainingMin < 0;
  const ready = formatClock(order.ready_at);

  const adjust = async (change: { action: "delay"; minutes: number } | { action: "ready_now" }) => {
    setError(null);
    setBusy(true);
    try {
      onUpdated(await api.adjustReadyTime(token, order.id, change));
    } catch (err) {
      setError(err instanceof ApiError && err.status === 429 ? t("prep.tooManyChanges") : t("orderCard.genericError"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-2" data-ready-overdue={overdue || undefined}>
      <div className={`rounded-md px-2 py-1.5 text-sm font-semibold ${overdue ? "bg-shiny-yellow text-navy" : "bg-navy/8 text-navy"}`}>
        <span role="timer" aria-live="off">
          {overdue
            ? t("prep.readyOverdue", { time: ready, n: -remainingMin })
            : remainingMin === 0
              ? t("prep.readyNow", { time: ready })
              : t("prep.readyIn", { time: ready, n: remainingMin })}
        </span>
        {order.estimated_delivery_at && (
          <span className="block text-xs font-medium text-navy/60">
            {t("prep.arriving", { time: formatClock(order.estimated_delivery_at) })}
          </span>
        )}
      </div>
      <div className="flex gap-2">
        <button
          type="button"
          disabled={busy}
          onClick={() => adjust({ action: "delay", minutes: 10 })}
          className="flex-1 min-h-10 rounded-full border border-navy/25 text-sm font-semibold text-navy hover:bg-navy/5 disabled:opacity-40"
        >
          {t("prep.plusTen")}
        </button>
        <button
          type="button"
          disabled={busy || overdue}
          onClick={() => adjust({ action: "ready_now" })}
          className="flex-1 min-h-10 rounded-full border border-navy/25 text-sm font-semibold text-navy hover:bg-navy/5 disabled:opacity-40"
        >
          {t("prep.markReady")}
        </button>
      </div>
      {error && <p className="text-sm text-diversity-red">{error}</p>}
    </div>
  );
}
