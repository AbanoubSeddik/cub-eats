import { useEffect, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { DailyReport, ReportDurationStats } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { Button, Card, StatusChip } from "../components/ui";

// End-of-day report — one day's orders, money (by payment method), per-
// driver cash/card to reconcile at closing, and service times. Its own tab
// rather than a section of Analytics: Analytics is a rolling 30-day
// stock-planning view, this is a single-day operational close-out with its
// own date picker and a print action — mixing the two would put a
// day selector next to a window it doesn't control, and make "print the
// report" print an unrelated chart too. Every number is computed server-
// side (apps/orders/reports.py); this screen only lays it out.

// The restaurant's day is a Berlin day (see reports.REPORT_TIMEZONE) —
// computed explicitly in that zone, not the browser's, so a staff laptop
// with a wrong/foreign OS timezone still lands on the right "today" and
// never asks for a day the server considers the future.
const REPORT_TIME_ZONE = "Europe/Berlin";

function todayInBerlin(): string {
  // en-CA formats as YYYY-MM-DD — exactly the API's (and <input type=date>'s) format.
  return new Intl.DateTimeFormat("en-CA", { timeZone: REPORT_TIME_ZONE }).format(new Date());
}

function shiftDay(isoDate: string, days: number): string {
  // Pure calendar arithmetic in UTC (noon, so no DST edge can ever roll
  // the date) — the result is a date label, not an instant.
  const [y, m, d] = isoDate.split("-").map(Number);
  const shifted = new Date(Date.UTC(y, m - 1, d + days, 12));
  return shifted.toISOString().slice(0, 10);
}

type PrintMode = "a4" | "receipt";

export function ReportScreen() {
  const { auth } = useAuth();
  const { t, i18n } = useTranslation();
  const today = todayInBerlin();
  const [date, setDate] = useState(today);
  const [report, setReport] = useState<DailyReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [printMode, setPrintMode] = useState<PrintMode>("a4");

  useEffect(() => {
    if (!auth) return;
    let cancelled = false;
    setLoading(true);
    api
      .getDailyReport(auth.token, date)
      .then((result) => {
        if (cancelled) return;
        setReport(result);
        setError(null);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.detail : t("report.loadError"));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [auth, date, t]);

  if (!auth) return null;

  // flushSync so the chosen layout (and its @page rule below) is actually
  // in the DOM before the browser snapshots the page for printing.
  const print = (mode: PrintMode) => {
    flushSync(() => setPrintMode(mode));
    window.print();
  };

  const formatDate = (iso: string) => {
    const [y, m, d] = iso.split("-").map(Number);
    return new Intl.DateTimeFormat(i18n.language, { dateStyle: "full", timeZone: "UTC" }).format(new Date(Date.UTC(y, m - 1, d, 12)));
  };

  const formatDuration = (seconds: number | null) => {
    if (seconds === null) return "—";
    const min = Math.floor(seconds / 60);
    const sec = seconds % 60;
    return min > 0 ? t("report.durationMinSec", { min, sec }) : t("report.durationSec", { sec });
  };

  // A localized name per known method, falling back to the backend's own
  // label for one this build doesn't know yet (data-driven — see
  // DailyReport's type comment).
  const methodLabel = (method: string, fallback: string) => t(`report.method.${method}`, { defaultValue: fallback });
  const driverColumnLabel = (method: string, fallback: string) =>
    t(`report.driverColumn.${method}`, { defaultValue: methodLabel(method, fallback) });

  return (
    <div className="space-y-4">
      {/* Only affects printing. A4 gets a real page size; receipt mode
          deliberately sets no size so the thermal printer's own paper width
          wins — the report reflows to it by itself, since print media
          queries see the page width (≈72mm on 80mm paper falls below
          Tailwind's sm: breakpoint, so every grid collapses to one
          column). */}
      <style>{printMode === "a4" ? "@page { size: A4; margin: 12mm; }" : "@page { margin: 2mm; }"}</style>

      <div className="flex flex-wrap items-center gap-2 print:hidden">
        <button
          onClick={() => setDate(shiftDay(date, -1))}
          className="rounded-full border border-navy/15 bg-white px-3 py-2 text-sm text-navy"
          aria-label={t("report.previousDay")}
        >
          {/* Arrows flip with the reading direction so "previous" always
              points backwards in time for RTL readers too. */}
          <span className="inline-block rtl:rotate-180" aria-hidden>
            ‹
          </span>
        </button>
        <input
          type="date"
          value={date}
          max={today}
          onChange={(e) => e.target.value && setDate(e.target.value > today ? today : e.target.value)}
          className="rounded-input border border-navy/15 px-3 py-2 text-sm text-navy bg-white"
          aria-label={t("report.dateLabel")}
        />
        <button
          onClick={() => setDate(shiftDay(date, 1))}
          disabled={date >= today}
          className="rounded-full border border-navy/15 bg-white px-3 py-2 text-sm text-navy disabled:opacity-30"
          aria-label={t("report.nextDay")}
        >
          <span className="inline-block rtl:rotate-180" aria-hidden>
            ›
          </span>
        </button>
        {date !== today && (
          <button onClick={() => setDate(today)} className="text-sm text-navy/60 px-2">
            {t("report.today")}
          </button>
        )}
        <div className="flex-1" />
        {/* Print (A4) is this screen's one primary action → Mobility Blue;
            the receipt variant is the secondary alternative. */}
        <Button onClick={() => print("a4")} disabled={!report || loading}>
          {t("report.print")}
        </Button>
        <Button variant="secondary" onClick={() => print("receipt")} disabled={!report || loading}>
          {t("report.printReceipt")}
        </Button>
      </div>

      {loading && !report ? (
        <p className="text-sm text-navy/40 py-10 text-center">{t("report.loading")}</p>
      ) : error ? (
        <p className="text-sm text-diversity-red">{error}</p>
      ) : report ? (
        <article
          className={`report-sheet space-y-4 ${loading ? "opacity-50" : ""}`}
          data-print-mode={printMode}
          aria-busy={loading}
        >
          <header>
            <p className="text-label text-navy/50">{t("report.title")}</p>
            <h2 className="text-title text-navy">{auth.restaurantName}</h2>
            <p className="text-sm text-navy/70">{formatDate(report.date)}</p>
            {report.is_today && <p className="text-sm text-navy/50 mt-1">{t("report.dayInProgress")}</p>}
            <p className="hidden print:block text-xs text-navy/50 mt-1">
              {t("report.printedAt", {
                time: new Intl.DateTimeFormat(i18n.language, { dateStyle: "short", timeStyle: "short", timeZone: REPORT_TIME_ZONE }).format(
                  new Date(),
                ),
              })}
            </p>
          </header>

          <Section title={t("report.ordersTitle")}>
            <div className="report-grid grid grid-cols-2 sm:grid-cols-5 gap-3">
              <Tile label={<StatusChip status="delivered" />} value={report.orders.delivered} />
              <Tile label={<StatusChip status="refused" />} value={report.orders.refused} />
              <Tile label={<StatusChip status="cancelled" />} value={report.orders.cancelled} />
              <Tile label={<StatusChip status="expired" />} value={report.orders.expired} />
              <Tile label={<span className="text-label text-navy/50">{t("report.inProgress")}</span>} value={report.orders.in_progress} />
            </div>
            {report.orders.in_progress > 0 && <p className="text-xs text-navy/50 mt-2">{t("report.inProgressNote")}</p>}
          </Section>

          <Section title={t("report.moneyTitle")} note={t("report.moneyNote")}>
            <dl className="space-y-1 mb-4 max-w-[24rem]">
              <MoneyRow label={t("report.gross")} amount={report.money.gross} />
              <MoneyRow label={t("report.discounts")} amount={report.money.discounts} negative />
              <MoneyRow label={t("report.net")} amount={report.money.net} strong />
            </dl>

            <Table
              head={[t("report.paymentMethod"), t("report.orders"), t("report.gross"), t("report.discounts"), t("report.net")]}
              rows={report.payment_methods.map((m) => [
                // A method the driver never collects ("Paid in app": the
                // money is already in the restaurant's Stripe account) gets
                // an explicit note, so nobody looks for it in the cash drawer.
                m.collected_on_delivery ? (
                  methodLabel(m.method, m.label)
                ) : (
                  <span key="l">
                    {methodLabel(m.method, m.label)}
                    <span className="block text-xs text-navy/50">{t("report.notCollected")}</span>
                  </span>
                ),
                <Num key="n">{m.orders}</Num>,
                <Money key="g" amount={m.gross} />,
                <Money key="d" amount={m.discounts} negative />,
                <Money key="t" amount={m.net} strong />,
              ])}
            />
          </Section>

          <Section title={t("report.driversTitle")} note={t("report.driversNote")}>
            {report.drivers.length === 0 ? (
              <p className="text-sm text-navy/40">{t("report.noDeliveries")}</p>
            ) : (
              <Table
                head={[
                  t("report.driver"),
                  t("report.deliveries"),
                  ...report.payment_methods.map((m) => driverColumnLabel(m.method, m.label)),
                  t("report.total"),
                ]}
                rows={report.drivers.map((d) => [
                  d.name ?? (
                    <span key="name" className="italic text-navy/60">
                      {t("report.noDriver")}
                    </span>
                  ),
                  <Num key="n">{d.deliveries}</Num>,
                  ...d.by_method.map((m) => {
                    // Not-collected columns (paid in app) are muted: they're
                    // in the driver's total for completeness but nothing to
                    // hand over at closing.
                    const collected = report.payment_methods.find((pm) => pm.method === m.method)?.collected_on_delivery ?? true;
                    return collected ? (
                      <Money key={m.method} amount={m.net} strong={m.method === "cash"} />
                    ) : (
                      <span key={m.method} className="text-navy/40">
                        <Money amount={m.net} />
                      </span>
                    );
                  }),
                  <Money key="t" amount={d.net} />,
                ])}
              />
            )}
          </Section>

          <Section title={t("report.serviceTitle")}>
            <div className="report-grid grid grid-cols-1 sm:grid-cols-2 gap-3">
              <DurationTile label={t("report.placedToConfirmed")} stats={report.service.placed_to_confirmed} format={formatDuration} />
              <DurationTile label={t("report.confirmedToDelivered")} stats={report.service.confirmed_to_delivered} format={formatDuration} />
            </div>
          </Section>
        </article>
      ) : null}
    </div>
  );
}

function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <Card className="report-card print:shadow-none print:rounded-none print:border-t print:border-navy/30 print:px-0 print:break-inside-avoid">
      <h3 className="text-label text-navy/50 mb-1">{title}</h3>
      {note && <p className="text-xs text-navy/40 mb-3">{note}</p>}
      {!note && <div className="mb-2" />}
      {children}
    </Card>
  );
}

function Tile({ label, value }: { label: ReactNode; value: number }) {
  return (
    <div className="rounded-input bg-light-grey px-3 py-2 print:bg-transparent print:px-0">
      <div className="mb-1">{label}</div>
      <p className="text-display text-navy print:text-xl">{value}</p>
    </div>
  );
}

function DurationTile({ label, stats, format }: { label: string; stats: ReportDurationStats; format: (s: number | null) => string }) {
  const { t } = useTranslation();
  return (
    <div className="rounded-input bg-light-grey px-3 py-2 print:bg-transparent print:px-0">
      <p className="text-sm font-medium text-navy mb-1">{label}</p>
      <p className="text-sm text-navy/70">
        {t("report.average")}: <span className="text-price text-navy">{format(stats.avg_seconds)}</span>
        {" · "}
        {t("report.max")}: <span className="text-price text-navy">{format(stats.max_seconds)}</span>
      </p>
      <p className="text-xs text-navy/40">{t("report.basedOn", { n: stats.orders })}</p>
    </div>
  );
}

// Same "€" + backend decimal string rendering as every other price in this
// dashboard (OrderCard, MenuItemRow…). Wrapped in an LTR-isolated <bdi> so
// "−€1.50" never gets its sign/symbol reordered inside Arabic RTL text.
function Money({ amount, negative, strong }: { amount: string; negative?: boolean; strong?: boolean }) {
  const isZero = parseFloat(amount) === 0;
  return (
    <bdi dir="ltr" className={`tabular-nums whitespace-nowrap ${strong ? "font-semibold text-navy" : "text-navy/80"}`}>
      {negative && !isZero ? "−" : ""}€{amount}
    </bdi>
  );
}

function Num({ children }: { children: ReactNode }) {
  return <span className="tabular-nums">{children}</span>;
}

function MoneyRow({ label, amount, negative, strong }: { label: string; amount: string; negative?: boolean; strong?: boolean }) {
  return (
    <div className={`flex items-baseline justify-between gap-4 ${strong ? "border-t border-navy/10 pt-1" : ""}`}>
      <dt className={`text-sm ${strong ? "font-semibold text-navy" : "text-navy/70"}`}>{label}</dt>
      <dd className={strong ? "text-price" : "text-sm"}>
        <Money amount={amount} negative={negative} strong={strong} />
      </dd>
    </div>
  );
}

// Plain semantic table (not a grid of divs) so it prints with real column
// alignment and screen readers get header associations. `text-start`/
// `text-end` (logical, not left/right) so columns mirror correctly in RTL.
function Table({ head, rows }: { head: ReactNode[]; rows: ReactNode[][] }) {
  return (
    <div className="overflow-x-auto print:overflow-visible">
      <table className="report-table w-full text-sm">
        <thead>
          <tr className="border-b border-navy/10">
            {head.map((h, i) => (
              <th key={i} scope="col" className={`py-1.5 pe-3 font-medium text-navy/50 ${i === 0 ? "text-start" : "text-end"}`}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((cells, r) => (
            <tr key={r} className="border-b border-navy/5 last:border-0">
              {cells.map((c, i) =>
                i === 0 ? (
                  <th key={i} scope="row" className="py-1.5 pe-3 text-start font-medium text-navy">
                    {c}
                  </th>
                ) : (
                  <td key={i} className="py-1.5 pe-3 text-end">
                    {c}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
