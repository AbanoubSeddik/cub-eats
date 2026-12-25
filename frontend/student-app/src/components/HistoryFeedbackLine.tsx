import { useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import { CATEGORY_LABELS, STATUS_LABELS, type MyFeedbackIndex, type RatingValue } from "../lib/feedback";

// Compact rating/report state on a history row. A quick 👍/👎 here saves a
// value-only rating; tags, comment, editing and "Problem with my order"
// live on the order's tracking screen (/orders/:id#feedback).

// Client-side hints only (the server enforces the real windows, measured
// from delivery): rating 7 days, reports 48 h — placed_at + a margin here.
const RATE_WINDOW_MS = 7 * 24 * 3600 * 1000;
const REPORT_WINDOW_MS = 72 * 3600 * 1000;

export function HistoryFeedbackLine({
  token, orderId, status, placedAt, entry, onRated,
}: {
  token: string;
  orderId: number;
  status: string;
  placedAt: string;
  entry: MyFeedbackIndex[string] | undefined;
  onRated: (value: RatingValue) => void;
}) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (status !== "delivered") return null;

  const rating = entry?.rating;
  const report = entry?.report;
  const age = Date.now() - new Date(placedAt).getTime();
  const recent = age < RATE_WINDOW_MS;
  const canReport = age < REPORT_WINDOW_MS;
  if (!rating && !report && !recent) return null;

  const rate = async (value: RatingValue) => {
    setSaving(true);
    setError(null);
    try {
      await api.rateOrder(token, orderId, { value, tags: [], comment: "" });
      onRated(value);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't save your rating.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mb-3 text-sm text-navy/70">
      <div className="flex items-center justify-between gap-2">
        {rating ? (
          <span>You rated it {rating.value === "up" ? "👍" : "👎"}</span>
        ) : recent ? (
          <span className="flex items-center gap-2">
            How was it?
            {(["up", "down"] as RatingValue[]).map((v) => (
              <button
                key={v}
                disabled={saving}
                aria-label={v === "up" ? "Thumbs up" : "Thumbs down"}
                onClick={() => rate(v)}
                className="pressable h-11 w-11 rounded-full bg-sunken text-lg disabled:opacity-40"
              >
                {v === "up" ? "👍" : "👎"}
              </button>
            ))}
          </span>
        ) : (
          <span />
        )}
        {(report || canReport) && (
          <Link to={`/orders/${orderId}#feedback`} className="inline-flex min-h-11 items-center text-navy font-medium underline underline-offset-2 shrink-0">
            {report ? `${CATEGORY_LABELS[report.category]}: ${STATUS_LABELS[report.status]}` : "Problem with my order"}
          </Link>
        )}
      </div>
      {error && <p className="text-diversity-red mt-1">{error}</p>}
    </div>
  );
}
