import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import type { RestaurantSummary } from "../lib/types";
import { Badge, Card } from "../components/ui";
import { RestaurantAvatar } from "../components/RestaurantAvatar";

export function RestaurantsScreen() {
  const [restaurants, setRestaurants] = useState<RestaurantSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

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
        {restaurants?.map((restaurant) => (
          // Closed restaurants stay in the list (not filtered out) — just
          // badged and slightly dimmed — so a student can still see what's
          // on the menu; ordering itself is what's blocked (see
          // RestaurantMenuScreen + server-side enforcement).
          <Link key={restaurant.id} to={`/restaurants/${restaurant.id}`} className="block">
            <Card
              className={`flex items-center gap-3 hover:shadow-[0_2px_4px_rgba(0,32,77,0.08),0_8px_20px_rgba(0,32,77,0.12)] dark:hover:shadow-[0_2px_4px_rgba(0,0,0,0.3),0_8px_20px_rgba(0,0,0,0.4)] transition-shadow duration-150 ${
                restaurant.is_active ? "" : "opacity-60"
              }`}
            >
              <RestaurantAvatar name={restaurant.name} imageUrl={restaurant.image_url} size={56} />
              <span className="flex-1 text-base font-medium text-navy">{restaurant.name}</span>
              {!restaurant.is_active && <Badge color="var(--color-navy-solid)">Closed</Badge>}
              <span className="text-navy/25">&#8250;</span>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  );
}
