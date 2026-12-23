import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { FeedbackAnalytics } from "../lib/feedback";
import { Card } from "./ui";

// "% thumbs up last 30 days" + top complaint categories (apps/feedback).
// Order rating = the payer's rating; rejected problem reports don't count.
export function FeedbackAnalyticsCard({ token }: { token: string }) {
  const { t } = useTranslation();
  const [data, setData] = useState<FeedbackAnalytics | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getFeedbackAnalytics(token)
      .then(setData)
      .catch((err) => setError(err instanceof ApiError ? err.detail : t("feedback.loadError")));
  }, [token, t]);

  const pct = (v: number | null) => (v === null ? "—" : `${Math.round(v * 100)}%`);

  return (
    <Card>
      <h2 className="text-label text-navy/50 mb-1">{t("feedback.analyticsTitle")}</h2>
      {data && <p className="text-sm text-navy/40 mb-4">{t("analytics.windowNote", { days: data.window_days })}</p>}
      {error && <p className="text-sm text-diversity-red">{error}</p>}
      {!error && !data && <p className="text-sm text-navy/40 py-6 text-center">{t("analytics.loading")}</p>}
      {data && (
        <div className="grid gap-6 sm:grid-cols-2">
          <div>
            {data.rated_orders === 0 ? (
              <p className="text-sm text-navy/50">{t("feedback.noRatings")}</p>
            ) : (
              <>
                <p className="text-3xl font-bold text-navy tabular-nums">
                  👍 <bdi dir="ltr">{pct(data.thumbs_up_rate)}</bdi>
                </p>
                <p className="text-sm text-navy/50 mt-1">
                  {t("feedback.ratedOf", { rated: data.rated_orders, delivered: data.delivered_orders })}
                </p>
                {data.top_down_tags.length > 0 && (
                  <p className="text-sm text-navy/60 mt-3">
                    {t("feedback.downTags")}:{" "}
                    {data.top_down_tags.map((d) => `${t(`feedback.tags.${d.tag}`)} (${d.count})`).join(", ")}
                  </p>
                )}
              </>
            )}
          </div>
          <div>
            <h3 className="text-sm font-medium text-navy mb-2">{t("feedback.topComplaints")}</h3>
            {data.top_complaints.length === 0 ? (
              <p className="text-sm text-navy/50">{t("feedback.noComplaints")}</p>
            ) : (
              <ul className="space-y-1">
                {data.top_complaints.map((c) => (
                  <li key={c.category} className="flex justify-between gap-3 text-sm text-navy/80">
                    <span>{t(`feedback.categories.${c.category}`)}</span>
                    <span className="tabular-nums text-navy/60">{t("feedback.complaintCount", { n: c.count })}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}
