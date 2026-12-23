import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { TopItem } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { Card } from "../components/ui";
import { FeedbackAnalyticsCard } from "../components/FeedbackAnalyticsCard";

// Restaurant self-service analytics — deliberately scoped to this one
// restaurant's own data only, same "restaurant looking at itself" boundary
// as the rest of Manage (see CLAUDE.md's Current build scope: the
// founder-facing cross-restaurant admin/analytics panel stays deferred).
// One clear insight for now — most-ordered items, for stock planning —
// rather than a sprawling dashboard; more views can be added later once
// this one's proven useful.
export function AnalyticsScreen() {
  const { auth } = useAuth();
  const { t } = useTranslation();
  const [items, setItems] = useState<TopItem[] | null>(null);
  const [windowDays, setWindowDays] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!auth) return;
    api
      .getTopItems(auth.token)
      .then((result) => {
        setItems(result.items);
        setWindowDays(result.window_days);
      })
      .catch((err) => setError(err instanceof ApiError ? err.detail : t("analytics.loadError")));
  }, [auth, t]);

  if (!auth) return null;

  const maxQuantity = items && items.length > 0 ? items[0].quantity : 0;

  return (
    <div className="space-y-4">
      <FeedbackAnalyticsCard token={auth.token} />
      <Card>
        <h2 className="text-label text-navy/50 mb-1">{t("analytics.topItems")}</h2>
        {windowDays !== null && <p className="text-sm text-navy/40 mb-4">{t("analytics.windowNote", { days: windowDays })}</p>}

        {error && <p className="text-sm text-diversity-red">{error}</p>}
        {!error && items === null && <p className="text-sm text-navy/40 py-10 text-center">{t("analytics.loading")}</p>}
        {!error && items !== null && items.length === 0 && (
          <p className="text-sm text-navy/40 py-10 text-center">{t("analytics.empty")}</p>
        )}

        {items && items.length > 0 && (
          <ul className="space-y-3">
            {items.map((item, i) => (
              <li key={item.name} className="flex items-center gap-3">
                <span className="w-5 shrink-0 text-sm font-medium text-navy/40 text-end">{i + 1}</span>
                <div className="flex-1 min-w-0">
                  <div className="flex items-baseline justify-between gap-2 mb-1">
                    <span className="text-sm font-medium text-navy truncate">{item.name}</span>
                    <span className="text-sm text-navy/60 shrink-0">{t("analytics.quantitySold", { count: item.quantity })}</span>
                  </div>
                  {/* Navy, not Mobility Blue — this is a static data bar, not
                      this screen's primary CTA and not anything genuinely
                      "in motion" (see CLAUDE.md's color rules), so Mobility
                      Blue doesn't apply here despite this being the
                      screen's main visual element. */}
                  <div className="h-2 rounded-full bg-navy/8 overflow-hidden">
                    <div
                      className="h-full rounded-full bg-navy/70"
                      style={{ width: `${maxQuantity > 0 ? (item.quantity / maxQuantity) * 100 : 0}%` }}
                    />
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
