import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Order, OrderStatus } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { HistoryOrderRow } from "../components/HistoryOrderRow";
import { Button, Input } from "../components/ui";
import type { OrderFeedbackIndex } from "../lib/feedback";

// Every status a past order can end up in — DashboardOrderHistoryView only
// ever returns these (see its own DASHBOARD_HISTORY_STATUSES), so the
// filter dropdown offers exactly this set, not the full OrderStatus union.
const HISTORY_STATUSES: OrderStatus[] = ["delivered", "refused", "cancelled", "expired"];

// The restaurant's own full order history — every order that's reached a
// terminal state, searchable/filterable. Distinct from Queue (live,
// WS-driven, only placed/confirmed) — see CLAUDE.md's "Order history tab
// for restaurants" section.
export function HistoryScreen() {
  const { auth } = useAuth();
  const { t } = useTranslation();
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<OrderStatus | "">("");
  const [orders, setOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // Paginated endpoint: next page to fetch for the current filters, or
  // null when there is none.
  const [nextPage, setNextPage] = useState<number | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<OrderFeedbackIndex>({});

  // Debounced — same 300ms pattern as the student app's address search
  // (lib/photon.ts, via LocationPickerScreen) — avoids firing a request on
  // every keystroke while staff are still typing a name/number.
  useEffect(() => {
    if (!auth) return;
    setLoading(true);
    const timer = setTimeout(() => {
      api
        .listOrderHistory(auth.token, { q: query.trim() || undefined, status: statusFilter || undefined })
        .then((page) => {
          setOrders(page.results);
          setNextPage(page.next ? 2 : null);
          setLoadMoreError(null);
          setError(null);
        })
        .catch((err) => setError(err instanceof ApiError ? err.detail : t("history.loadError")))
        .finally(() => setLoading(false));
    }, 300);
    return () => clearTimeout(timer);
  }, [auth, query, statusFilter, t]);

  // Ratings/problem categories for the listed orders (best-effort — the
  // list renders without them). Capped at the endpoint's 200 ids.
  useEffect(() => {
    if (!auth || orders.length === 0) return;
    api.getOrderFeedback(auth.token, orders.slice(0, 200).map((o) => o.id)).then(setFeedback).catch(() => {});
  }, [auth, orders]);

  if (!auth) return null;

  const filters = { q: query.trim() || undefined, status: statusFilter || undefined };

  const loadMore = async () => {
    if (nextPage === null || loadingMore) return;
    setLoadingMore(true);
    setLoadMoreError(null);
    try {
      const page = await api.listOrderHistory(auth.token, filters, nextPage);
      // De-dupe: an order finishing meanwhile shifts every page by one.
      setOrders((prev) => {
        const seen = new Set(prev.map((o) => o.id));
        return [...prev, ...page.results.filter((o) => !seen.has(o.id))];
      });
      setNextPage(page.next ? nextPage + 1 : null);
    } catch (err) {
      setLoadMoreError(err instanceof ApiError ? err.detail : t("history.loadMoreError"));
    } finally {
      setLoadingMore(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row gap-2">
        {/* One search box covers order number, student name, phone, and
            driver name (server-side OR-match — see
            apps/orders/views.DashboardOrderHistoryView) rather than four
            separate fields, since staff searching "some order for Alex"
            don't know in advance which field will match. Combined with the
            status dropdown (AND), not replacing it. */}
        <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("history.searchPlaceholder")} className="flex-1" />
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as OrderStatus | "")}
          className="rounded-input border border-navy/15 px-3 py-2 text-sm text-navy bg-white"
        >
          <option value="">{t("history.statusAll")}</option>
          {HISTORY_STATUSES.map((s) => (
            <option key={s} value={s}>
              {t(`status.${s}`)}
            </option>
          ))}
        </select>
      </div>

      {loading ? (
        <p className="text-sm text-navy/40 py-10 text-center">{t("history.loading")}</p>
      ) : error ? (
        <p className="text-sm text-diversity-red">{error}</p>
      ) : orders.length === 0 ? (
        <p className="text-sm text-navy/40 py-10 text-center">{t("history.empty")}</p>
      ) : (
        <div className="space-y-2">
          {orders.map((order) => (
            <HistoryOrderRow key={order.id} order={order} feedback={feedback[String(order.id)]} />
          ))}
          {orders.some((o) => o.student_phone_masked) && (
            <p className="text-xs text-navy/40 pt-1">{t("history.phoneMaskedHint")}</p>
          )}
          {nextPage !== null && (
            <div className="pt-2">
              {loadMoreError && <p className="text-sm text-diversity-red mb-2">{loadMoreError}</p>}
              <Button variant="secondary" onClick={loadMore} disabled={loadingMore} fullWidth>
                {loadingMore ? t("history.loadingMore") : t("history.loadMore")}
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
