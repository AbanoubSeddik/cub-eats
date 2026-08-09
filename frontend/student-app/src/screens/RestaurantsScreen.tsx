import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import type { RestaurantSummary } from "../lib/types";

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
    <div className="px-4 py-4">
      <h1 className="text-xl font-bold text-neutral-900 mb-3">Restaurants near you</h1>

      {error && <p className="text-sm text-red-600">{error}</p>}
      {!restaurants && !error && <p className="text-sm text-neutral-400 py-6 text-center">Loading restaurants…</p>}
      {restaurants?.length === 0 && <p className="text-sm text-neutral-500 py-6 text-center">No restaurants available right now.</p>}

      <div className="space-y-3">
        {restaurants?.map((restaurant) => (
          <Link
            key={restaurant.id}
            to={`/restaurants/${restaurant.id}`}
            className="flex items-center gap-3 rounded-xl border border-neutral-200 bg-white px-4 py-4 hover:border-neutral-300 hover:shadow-sm transition"
          >
            <span className="h-11 w-11 rounded-lg bg-brand/10 text-brand flex items-center justify-center font-bold text-lg shrink-0">
              {restaurant.name[0]}
            </span>
            <span className="flex-1 font-medium text-neutral-900">{restaurant.name}</span>
            <span className="text-neutral-300">&#8250;</span>
          </Link>
        ))}
      </div>
    </div>
  );
}
