import { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import type { RestaurantMenu, RestaurantSummary } from "../lib/types";

/** Every restaurant's public menu, fetched in parallel once the list is
 * known and kept in a module-level cache for the session, so search and
 * the "Deals" chip work instantly when the student comes back to Home. At
 * pilot scale (≈6 restaurants) that's a handful of small JSON requests;
 * the list itself never waits on them. `refresh()` drops the cache (pull
 * to refresh). */
const cache = new Map<number, { menu: RestaurantMenu; at: number }>();
const MAX_AGE_MS = 5 * 60 * 1000;

export function useAllMenus(restaurants: RestaurantSummary[] | null) {
  const [menus, setMenus] = useState<Map<number, RestaurantMenu>>(() => {
    const m = new Map<number, RestaurantMenu>();
    for (const [id, entry] of cache) m.set(id, entry.menu);
    return m;
  });
  const [generation, setGeneration] = useState(0);

  useEffect(() => {
    if (!restaurants) return;
    let active = true;
    const now = Date.now();
    for (const r of restaurants) {
      const hit = cache.get(r.id);
      if (hit && now - hit.at < MAX_AGE_MS) continue;
      api
        .getRestaurantMenu(r.id)
        .then((menu) => {
          cache.set(r.id, { menu, at: Date.now() });
          if (active) setMenus((prev) => new Map(prev).set(r.id, menu));
        })
        .catch(() => {}); // search just won't include that restaurant's dishes
    }
    return () => {
      active = false;
    };
  }, [restaurants, generation]);

  const refresh = useCallback(() => {
    cache.clear();
    setGeneration((g) => g + 1);
  }, []);

  return { menus, refresh };
}
