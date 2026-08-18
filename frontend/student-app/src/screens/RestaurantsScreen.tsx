import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import type { RestaurantSummary } from "../lib/types";
import { Badge, Card } from "../components/ui";
import { restaurantAccent } from "../lib/identity";
import { useTheme } from "../context/ThemeContext";

export function RestaurantsScreen() {
  const [restaurants, setRestaurants] = useState<RestaurantSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { theme } = useTheme();

  useEffect(() => {
    api
      .listRestaurants()
      .then(setRestaurants)
      .catch(() => setError("Couldn't load restaurants. Is the backend running?"));
  }, []);

  return (
    <div className="px-page py-page">
      <h1 className="text-title text-navy mb-3">Restaurants near you</h1>

      {error && <p className="text-sm text-diversity-red">{error}</p>}
      {!restaurants && !error && <p className="text-sm text-navy/40 py-6 text-center">Loading restaurants…</p>}
      {restaurants?.length === 0 && <p className="text-sm text-navy/50 py-6 text-center">No restaurants available right now.</p>}

      <div className="space-y-sm">
        {restaurants?.map((restaurant) => {
          // Closed restaurants stay in the list (not filtered out) — just
          // badged and slightly dimmed — so a student can still see what's
          // on the menu; ordering itself is what's blocked (see
          // RestaurantMenuScreen + server-side enforcement).
          const accent = restaurantAccent(restaurant.name, theme === "dark");
          return (
            <Link key={restaurant.id} to={`/restaurants/${restaurant.id}`} className="block">
              <Card
                padded={false}
                className={`overflow-hidden hover:shadow-[0_2px_4px_rgba(0,32,77,0.08),0_8px_20px_rgba(0,32,77,0.12)] dark:hover:shadow-[0_2px_4px_rgba(0,0,0,0.3),0_8px_20px_rgba(0,0,0,0.4)] transition-shadow duration-150 ${
                  restaurant.is_active ? "" : "opacity-60"
                }`}
              >
                {/* Image-forward: a real photo gets real weight here (this
                    is the primary discovery screen), not just a small
                    corner avatar — falls back to the same gradient identity
                    treatment as the menu screen's hero when there's no
                    photo yet, just scaled to this card's size. */}
                <div className="relative h-36 w-full">
                  {restaurant.image_url ? (
                    <img src={restaurant.image_url} alt={restaurant.name} className="absolute inset-0 h-full w-full object-cover" />
                  ) : (
                    <div
                      className="absolute inset-0 flex items-center justify-center"
                      style={{ background: `linear-gradient(155deg, ${accent.tint}, var(--color-surface))` }}
                    >
                      <span style={{ color: accent.deep, fontSize: 56 }} className="font-extrabold leading-none">
                        {restaurant.name[0]}
                      </span>
                    </div>
                  )}
                  {!restaurant.is_active && (
                    <div className="absolute top-2.5 right-2.5">
                      <Badge color="var(--color-navy-solid)">Closed</Badge>
                    </div>
                  )}
                </div>
                <div className="flex items-center justify-between px-4 py-3">
                  <span className="text-base font-medium text-navy">{restaurant.name}</span>
                  <span className="text-navy/25">&#8250;</span>
                </div>
              </Card>
            </Link>
          );
        })}
      </div>
    </div>
  );
}
