import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { api, ApiError } from "../lib/api";
import type { StudentStats } from "../lib/types";
import { Button, Card } from "../components/ui";

type Period = "year" | "all";

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function euros(amount: string) {
  return `€${amount}`;
}

function formatDate(iso: string) {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
}

function plural(n: number, one: string, many: string) {
  return `${n} ${n === 1 ? one : many}`;
}

// The student's own delivered-order stats (GET /api/students/me/stats/ —
// numbers computed server-side in apps/orders/stats.py from snapshotted
// prices, delivered orders only). Reached from Profile. One fetch per
// period, nothing animated beyond what the design system already does:
// "delightful" here means big honest numbers and plain-language framing,
// not choreography (see CLAUDE.md's "Deliberately NOT borrowed" list).
//
// The same endpoint with ?year=<year> is what a future year-end "CUB Eats
// Wrapped" should render from — keep this screen a thin view over it.
export function StatsScreen() {
  const { auth } = useAuth();
  const navigate = useNavigate();
  const [period, setPeriod] = useState<Period>("year");
  // Cached per period, so flipping the selector back and forth is instant
  // after the first load of each.
  const [byPeriod, setByPeriod] = useState<Partial<Record<Period, StudentStats>>>({});
  const [error, setError] = useState<string | null>(null);
  const currentYear = new Date().getFullYear();

  useEffect(() => {
    if (!auth || byPeriod[period]) return;
    let cancelled = false;
    setError(null);
    api
      .getStudentStats(auth.token, period === "all" ? "all" : { year: currentYear })
      .then((stats) => {
        if (!cancelled) setByPeriod((prev) => ({ ...prev, [period]: stats }));
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.detail : "Couldn't load your stats.");
      });
    return () => {
      cancelled = true;
    };
    // byPeriod is a dependency only so the guard above sees the latest
    // cache; once the current period is cached the re-run is a no-op.
  }, [auth, period, currentYear, byPeriod]);

  if (!auth) return null;

  const stats = byPeriod[period];
  const periodPhrase = period === "year" ? `in ${currentYear}` : "so far";

  return (
    <div className="px-page py-page pb-8">
      <h1 className="text-title text-navy mb-4">Your stats</h1>

      {/* Segmented control — Navy-solid for the selected segment, same
          treatment as checkout's cash/card chips: a static choice, not a
          CTA, so not Mobility Blue. */}
      <div role="tablist" aria-label="Period" className="inline-flex rounded-full border border-navy/20 p-1 mb-4">
        {(["year", "all"] as const).map((p) => (
          <button
            key={p}
            role="tab"
            aria-selected={period === p}
            onClick={() => setPeriod(p)}
            className={`rounded-full px-4 py-1.5 text-sm font-medium transition-colors duration-150 ${
              period === p ? "bg-navy-solid text-white" : "text-navy/70"
            }`}
          >
            {p === "year" ? "This year" : "All time"}
          </button>
        ))}
      </div>

      {error && <p className="text-sm text-diversity-red">{error}</p>}
      {!stats && !error && <p className="text-sm text-navy/40 py-6 text-center">Loading…</p>}

      {stats && stats.delivered_orders === 0 && (
        <Card className="flex flex-col items-center text-center gap-2 py-8">
          <p className="text-display text-navy">0</p>
          <h2 className="text-base font-semibold text-navy">
            {period === "year" ? `No delivered orders in ${currentYear} yet` : "No delivered orders yet"}
          </h2>
          <p className="text-body text-navy/60 max-w-[20rem]">
            Your favourite spot, go-to dish and usual order time show up here once your first order arrives.
          </p>
          <div className="w-full flex flex-col gap-2 mt-3">
            <Button fullWidth onClick={() => navigate("/restaurants")}>
              Find something to eat
            </Button>
            {period === "year" && (
              <Button variant="secondary" fullWidth onClick={() => setPeriod("all")}>
                See all time
              </Button>
            )}
          </div>
        </Card>
      )}

      {stats && stats.delivered_orders > 0 && (
        <div className="flex flex-col gap-sm">
          <Card>
            <h2 className="text-label text-navy/50 mb-1">Orders delivered</h2>
            <p className="text-display text-navy">{stats.delivered_orders}</p>
            {stats.first_order_at && (
              <p className="text-sm text-navy/60 mt-1">
                {period === "year" ? "First one this year" : "Your first"}: {formatDate(stats.first_order_at)}
              </p>
            )}
          </Card>

          <Card>
            <h2 className="text-label text-navy/50 mb-1">Spent {periodPhrase}</h2>
            <p className="text-display text-navy mb-3">{euros(stats.spent.total)}</p>
            <div className="flex flex-col divide-y divide-navy/10 text-sm">
              <div className="flex items-baseline justify-between gap-3 py-2">
                <span className="text-navy/70">
                  Food <span className="text-navy/40">— paid to restaurants, after deals</span>
                </span>
                <span className="text-price text-navy">{euros(stats.spent.food_net)}</span>
              </div>
              <div className="flex items-baseline justify-between gap-3 py-2">
                <span className="text-navy/70">CUB Eats service fees</span>
                <span className="text-price text-navy">{euros(stats.spent.service_fees)}</span>
              </div>
            </div>
          </Card>

          {stats.favourite_restaurant && (
            <Card>
              <h2 className="text-label text-navy/50 mb-1">Favourite restaurant</h2>
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-title text-navy truncate">{stats.favourite_restaurant.name}</p>
                  <p className="text-sm text-navy/60">{plural(stats.favourite_restaurant.orders, "order", "orders")}</p>
                </div>
                <Button variant="secondary" size="sm" onClick={() => navigate(`/restaurants/${stats.favourite_restaurant!.id}`)}>
                  Menu
                </Button>
              </div>
            </Card>
          )}

          {stats.top_dishes.length > 0 && (
            <Card>
              <h2 className="text-label text-navy/50 mb-2">Top dishes</h2>
              <ol className="flex flex-col gap-2">
                {stats.top_dishes.map((dish, index) => (
                  <li key={dish.name} className="flex items-center gap-3">
                    <span className="text-title text-navy/30 w-6 text-center tabular-nums">{index + 1}</span>
                    <span className="flex-1 min-w-0 truncate text-base text-navy">{dish.name}</span>
                    <span className="text-sm text-navy/60 tabular-nums">×{dish.quantity}</span>
                  </li>
                ))}
              </ol>
            </Card>
          )}

          <div className="grid grid-cols-2 gap-sm">
            {stats.most_common_hour && (
              <Card>
                <h2 className="text-label text-navy/50 mb-1">Usual time</h2>
                <p className="text-title text-navy tabular-nums">
                  {String(stats.most_common_hour.hour).padStart(2, "0")}:00
                </p>
                <p className="text-xs text-navy/50">{plural(stats.most_common_hour.orders, "order", "orders")} in that hour</p>
              </Card>
            )}
            {stats.most_common_weekday && (
              <Card>
                <h2 className="text-label text-navy/50 mb-1">Usual day</h2>
                <p className="text-title text-navy">{WEEKDAYS[stats.most_common_weekday.weekday - 1]}</p>
                <p className="text-xs text-navy/50">{plural(stats.most_common_weekday.orders, "order", "orders")}</p>
              </Card>
            )}
          </div>

          {stats.drop_offs.length > 0 && (
            <Card>
              <h2 className="text-label text-navy/50 mb-2">Where it went</h2>
              <ul className="flex flex-col gap-2">
                {stats.drop_offs.map((d) => (
                  <li key={`${d.kind}-${d.label}`} className="flex items-center gap-2">
                    {/* College colours are allowed here: this is the
                        drop-off context they're quarantined to. Custom
                        addresses get a neutral dot. */}
                    <span
                      className="inline-block h-2.5 w-2.5 rounded-full shrink-0"
                      style={{ backgroundColor: d.color ?? "var(--color-navy)", opacity: d.color ? 1 : 0.3 }}
                    />
                    <span className="flex-1 text-base text-navy">{d.label}</span>
                    <span className="text-sm text-navy/60 tabular-nums">{d.orders}</span>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          {stats.longest_weekly_streak > 1 && (
            <Card>
              <h2 className="text-label text-navy/50 mb-1">Longest streak</h2>
              <p className="text-title text-navy">{stats.longest_weekly_streak} weeks in a row</p>
              <p className="text-xs text-navy/50">At least one delivered order every week</p>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
