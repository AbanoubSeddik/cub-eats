import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import type { ActiveDeal, OrderHistoryEntry, OrderStatus, RestaurantMenu, RestaurantSummary } from "../lib/types";
import { Badge, Button, Chip, Skeleton } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { useReorder } from "../hooks/useReorder";
import { ReorderPreviewSheet } from "../components/ReorderPreviewSheet";
import { computeUsual, type UsualItem } from "../lib/usual";
import { useAllMenus } from "../hooks/useAllMenus";
import { usePullToRefresh } from "../hooks/usePullToRefresh";
import { PullIndicator } from "../components/PullIndicator";
import { RestaurantAvatar, RestaurantCover } from "../components/RestaurantAvatar";
import { EmptyState } from "../components/EmptyState";
import { IconChevron, IconClose, IconRepeat, IconSearch } from "../components/icons";
import { haptic } from "../lib/haptics";

const ACTIVE_STATUSES: OrderStatus[] = ["placed", "confirmed", "out_for_delivery"];

type Filter = { kind: "all" } | { kind: "open" } | { kind: "deals" } | { kind: "category"; name: string };

function greeting(date = new Date()): string {
  const h = date.getHours();
  if (h < 5) return "Late one";
  if (h < 11) return "Morning";
  if (h < 17) return "Afternoon";
  if (h < 22) return "Evening";
  return "Late one";
}

function dealLabel(deal: ActiveDeal): string {
  return deal.discount_type === "percentage" ? `${Number(deal.discount_value)}% off` : `€${deal.discount_value} off`;
}

// Accent- and case-insensitive matching ("doner" finds "Döner").
function fold(s: string): string {
  return s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

interface DishHit {
  restaurant: RestaurantSummary;
  id: number;
  name: string;
  price: string;
  detail: string | null;
}

/** Home. Greeting, the live order (if any), "your usual", instant search
 * across every restaurant and dish, filter chips, then the restaurants. */
export function RestaurantsScreen() {
  const [restaurants, setRestaurants] = useState<RestaurantSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { auth } = useAuth();
  const navigate = useNavigate();
  const { preview, startReorder, confirmReorder, cancelReorder } = useReorder();

  const [name, setName] = useState<string | null>(null);
  const [history, setHistory] = useState<OrderHistoryEntry[] | null>(null);
  const [preparingUsual, setPreparingUsual] = useState(false);
  const [usualError, setUsualError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>({ kind: "all" });

  const { menus, refresh: refreshMenus } = useAllMenus(restaurants);

  const loadRestaurants = useCallback(
    () =>
      api
        .listRestaurants()
        .then((list) => {
          setRestaurants(list);
          setError(null);
        })
        .catch(() => setError("Couldn't load restaurants. Check your connection and pull to retry.")),
    [],
  );

  // History drives both "your usual" and the live-order pill. Fetched
  // independently of the restaurant list, so a slow/failed history fetch
  // never blocks browsing (the screen's actual job).
  const loadHistory = useCallback(() => {
    if (!auth) return Promise.resolve();
    return api
      .getOrderHistory(auth.token, 1, 50)
      .then((page) => setHistory(page.results))
      .catch(() => {});
  }, [auth]);

  useEffect(() => {
    loadRestaurants();
  }, [loadRestaurants]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  useEffect(() => {
    if (!auth) return;
    api
      .getStudentProfile(auth.token)
      .then((p) => setName(p.name))
      .catch(() => {});
  }, [auth]);

  const { pull, progress, refreshing } = usePullToRefresh(async () => {
    refreshMenus();
    await Promise.all([loadRestaurants(), loadHistory()]);
    haptic("success");
  });

  const usual: UsualItem | null = useMemo(() => (history ? computeUsual(history) : null), [history]);
  const activeOrder = useMemo(() => history?.find((o) => ACTIVE_STATUSES.includes(o.status)) ?? null, [history]);

  const categories = useMemo(() => {
    const counts = new Map<string, number>();
    for (const menu of menus.values()) {
      const seen = new Set<string>();
      for (const item of menu.menu_items) {
        const c = item.category?.trim();
        if (c && !seen.has(c)) {
          seen.add(c);
          counts.set(c, (counts.get(c) ?? 0) + 1);
        }
      }
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8).map(([c]) => c);
  }, [menus]);

  const dealsCount = useMemo(() => [...menus.values()].filter((m) => m.active_deal).length, [menus]);

  const filtered = useMemo(() => {
    if (!restaurants) return null;
    return restaurants.filter((r) => {
      const menu = menus.get(r.id);
      switch (filter.kind) {
        case "open":
          return r.is_active;
        case "deals":
          return !!menu?.active_deal;
        case "category":
          return !!menu?.menu_items.some((i) => i.category?.trim() === filter.name);
        default:
          return true;
      }
    });
  }, [restaurants, menus, filter]);

  const q = fold(query.trim());
  const searching = q.length > 0;
  const results = useMemo(() => {
    if (!searching || !restaurants) return null;
    const places = restaurants.filter((r) => fold(r.name).includes(q) || fold(menus.get(r.id)?.description ?? "").includes(q));
    const dishes: DishHit[] = [];
    for (const r of restaurants) {
      const menu = menus.get(r.id);
      if (!menu) continue;
      for (const item of menu.menu_items) {
        if (!item.is_available) continue;
        const hay = fold(`${item.name} ${item.category ?? ""} ${item.description ?? ""}`);
        if (hay.includes(q)) dishes.push({ restaurant: r, id: item.id, name: item.name, price: item.price, detail: item.description ?? item.category ?? null });
      }
      for (const b of menu.bundles) {
        if (fold(`${b.name} ${b.items.map((i) => i.name).join(" ")}`).includes(q)) {
          dishes.push({ restaurant: r, id: -b.id, name: b.name, price: b.price, detail: b.items.map((i) => `${i.quantity}× ${i.name}`).join(", ") });
        }
      }
    }
    // Open restaurants first, then by name — closed ones still show (you
    // can look), they're just not where you'd order from right now.
    dishes.sort((a, b) => Number(b.restaurant.is_active) - Number(a.restaurant.is_active) || a.name.localeCompare(b.name));
    return { places, dishes: dishes.slice(0, 30), loadingMenus: menus.size < restaurants.length };
  }, [searching, q, restaurants, menus]);

  const handleUsualTap = async () => {
    if (!usual) return;
    haptic("tap");
    setUsualError(null);
    setPreparingUsual(true);
    const result = await startReorder({
      restaurantId: usual.restaurantId,
      restaurantName: usual.restaurantName,
      restaurantImageUrl: usual.restaurantImageUrl,
      // Quantity 1, no carried-over notes — a fresh "one of my usual", not
      // a replay of one specific past order (history's Reorder does that).
      items: [{ menuItemId: usual.menuItemId, name: usual.itemName, quantity: 1, notes: null }],
    });
    if (!result.ok) setUsualError(result.message);
    setPreparingUsual(false);
  };

  const handleConfirm = () => {
    confirmReorder();
    haptic("success");
    navigate("/cart");
  };

  return (
    <div className="px-page pt-2 pb-8">
      <PullIndicator pull={pull} progress={progress} refreshing={refreshing} />

      {/* Greeting — the menu-board headline. */}
      <h1 className="text-hero text-ink animate-rise">
        {greeting()}
        {name ? `, ${name.split(" ")[0]}` : ""}.
        <span className="block text-ink/45">What are we eating?</span>
      </h1>

      {activeOrder && <ActiveOrderPill order={activeOrder} />}

      {/* Search: instant, client-side over the menus already fetched. */}
      <div className="sticky top-[calc(4rem+env(safe-area-inset-top))] z-20 -mx-page px-page pt-2 pb-3 bg-paper">
        <label className="relative block">
          <span className="sr-only">Search restaurants and dishes</span>
          <IconSearch size={20} className="pointer-events-none absolute start-4 top-1/2 -translate-y-1/2 text-ink/45" />
          <input
            type="search"
            inputMode="search"
            enterKeyHint="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search dishes or restaurants"
            className="w-full min-h-[3.25rem] rounded-full bg-surface ps-12 pe-12 text-base text-ink placeholder:text-ink/45 shadow-card border border-transparent focus:outline-none focus:border-signal [&::-webkit-search-cancel-button]:hidden"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery("")}
              aria-label="Clear search"
              className="pressable absolute end-1.5 top-1/2 -translate-y-1/2 h-10 w-10 rounded-full flex items-center justify-center text-ink/60"
            >
              <IconClose size={18} />
            </button>
          )}
        </label>

        {!searching && (
          <div className="mt-3 -mx-page px-page flex gap-2 overflow-x-auto no-scrollbar" role="group" aria-label="Filter restaurants">
            <Chip selected={filter.kind === "all"} onClick={() => setFilter({ kind: "all" })}>
              All
            </Chip>
            <Chip selected={filter.kind === "open"} onClick={() => setFilter({ kind: "open" })}>
              <span className="h-2 w-2 rounded-full bg-ok" aria-hidden="true" />
              Open now
            </Chip>
            {dealsCount > 0 && (
              <Chip selected={filter.kind === "deals"} onClick={() => setFilter({ kind: "deals" })} count={dealsCount}>
                Deals
              </Chip>
            )}
            {categories.map((c) => (
              <Chip key={c} selected={filter.kind === "category" && filter.name === c} onClick={() => setFilter({ kind: "category", name: c })}>
                {c}
              </Chip>
            ))}
          </div>
        )}
      </div>

      {searching && results ? (
        <SearchResults results={results} query={query} menus={menus} />
      ) : (
        <>
          {usual && filter.kind === "all" && (
            <div className="mb-5 animate-rise">
              <button
                onClick={handleUsualTap}
                disabled={preparingUsual || !usual.restaurantIsActive}
                className="pressable group w-full text-start rounded-card bg-ticket text-on-ticket p-4 flex items-center gap-4 shadow-lift disabled:opacity-60"
              >
                <RestaurantAvatar name={usual.restaurantName} imageUrl={usual.restaurantImageUrl} size={56} />
                <span className="flex-1 min-w-0">
                  <span className="block text-label text-on-ticket/60">{usual.isUsual ? "Your usual" : "Order it again"}</span>
                  <span className="block text-headline truncate">{usual.itemName}</span>
                  <span className="block text-sm text-on-ticket/65 truncate">
                    {preparingUsual
                      ? "Checking the menu…"
                      : !usual.restaurantIsActive
                        ? `${usual.restaurantName} is closed right now`
                        : `from ${usual.restaurantName}`}
                  </span>
                </span>
                <span className="h-11 w-11 shrink-0 rounded-full bg-sticker text-on-sticker flex items-center justify-center">
                  <IconRepeat size={20} />
                </span>
              </button>
              {usualError && <p className="text-sm text-bad mt-2">{usualError}</p>}
            </div>
          )}

          {error && (
            <div className="rounded-card bg-bad-soft px-4 py-3 mb-4">
              <p className="text-sm text-bad">{error}</p>
              <button onClick={loadRestaurants} className="mt-1 text-sm font-semibold text-ink underline underline-offset-2">
                Try again
              </button>
            </div>
          )}

          {!restaurants && !error && <RestaurantSkeletons />}

          {filtered?.length === 0 &&
            (restaurants?.length === 0 ? (
              <EmptyState title="No restaurants yet" body="Restaurants will show up here as soon as they join." />
            ) : (
              <EmptyState
                title={filter.kind === "open" ? "Everyone's closed right now" : "Nothing matches that filter"}
                body={filter.kind === "open" ? "Kitchens open up again soon — you can still look at their menus." : undefined}
                action={
                  <Button variant="secondary" size="sm" onClick={() => setFilter({ kind: "all" })}>
                    Show all restaurants
                  </Button>
                }
              />
            ))}

          <div className="grid gap-4">
            {filtered?.map((restaurant, i) => (
              <RestaurantCard key={restaurant.id} restaurant={restaurant} menu={menus.get(restaurant.id)} index={i} />
            ))}
          </div>
        </>
      )}

      <ReorderPreviewSheet preview={preview} onCancel={cancelReorder} onConfirm={handleConfirm} />
    </div>
  );
}

const ORDER_COPY: Record<string, string> = {
  placed: "is looking at your order",
  confirmed: "is cooking your order",
  out_for_delivery: "Your order is on the way",
};

function ActiveOrderPill({ order }: { order: OrderHistoryEntry }) {
  const moving = order.status === "out_for_delivery";
  const dot = order.status === "placed" ? "text-wait-fill bg-wait-fill" : moving ? "text-signal bg-signal" : "text-ok bg-ok";
  return (
    <Link
      to={`/orders/${order.id}`}
      className="pressable mt-5 mb-3 flex items-center gap-3 rounded-[1.75rem] bg-surface ps-4 pe-2 py-2 shadow-card animate-rise"
    >
      <span className={`h-2.5 w-2.5 shrink-0 rounded-full animate-live ${dot}`} aria-hidden="true" />
      <span className="flex-1 min-w-0 text-sm text-ink">
        <span className="font-semibold">{moving ? ORDER_COPY.out_for_delivery : `${order.restaurant_name} ${ORDER_COPY[order.status]}`}</span>
        <span className="block text-xs text-ink/55 tabular-nums">Order #{order.order_number}</span>
      </span>
      <span className="shrink-0 min-h-10 rounded-full bg-signal text-on-signal px-4 inline-flex items-center gap-1 text-sm font-semibold">
        Track
        <IconChevron size={16} className="rtl:rotate-180" />
      </span>
    </Link>
  );
}

function RestaurantCard({ restaurant, menu, index }: { restaurant: RestaurantSummary; menu: RestaurantMenu | undefined; index: number }) {
  const dishes = menu?.menu_items.filter((i) => i.is_available).length;
  return (
    <Link
      to={`/restaurants/${restaurant.id}`}
      className="pressable block rounded-card bg-surface shadow-card overflow-hidden animate-rise"
      style={{ animationDelay: `${Math.min(index, 5) * 40}ms` }}
    >
      <div className={`relative h-40 ${restaurant.is_active ? "" : "grayscale-[0.7] opacity-80"}`}>
        <RestaurantCover name={restaurant.name} imageUrl={restaurant.image_url} />
        {menu?.active_deal && (
          <span className="absolute top-3 end-3 rotate-[4deg] rounded-tile bg-sticker text-on-sticker px-3 py-1.5 text-sm font-extrabold shadow-card">
            {dealLabel(menu.active_deal)}
          </span>
        )}
        {!restaurant.is_active && (
          <span className="absolute top-3 start-3 rounded-full bg-ticket/90 text-on-ticket px-3 py-1 text-xs font-semibold">Closed now</span>
        )}
      </div>
      <div className="flex items-center gap-3 px-4 py-3.5">
        <div className="flex-1 min-w-0">
          <p className="text-headline text-ink truncate">{restaurant.name}</p>
          <p className="text-sm text-ink/55 truncate">
            {menu?.description ||
              (dishes !== undefined ? `${dishes} ${dishes === 1 ? "dish" : "dishes"}${menu?.bundles.length ? ` and ${menu.bundles.length} combo${menu.bundles.length > 1 ? "s" : ""}` : ""}` : "\u00a0")}
          </p>
        </div>
        {restaurant.is_active ? (
          <Badge color="var(--color-ok)" dot>
            Open
          </Badge>
        ) : (
          <IconChevron size={18} className="text-ink/30 rtl:rotate-180" />
        )}
      </div>
    </Link>
  );
}

function RestaurantSkeletons() {
  return (
    <div className="grid gap-4" aria-busy="true" aria-label="Loading restaurants">
      {[0, 1, 2].map((i) => (
        <div key={i} className="rounded-card bg-surface shadow-card overflow-hidden">
          <Skeleton className="h-40 rounded-none" />
          <div className="px-4 py-3.5 space-y-2">
            <Skeleton className="h-5 w-2/5" />
            <Skeleton className="h-4 w-1/4" />
          </div>
        </div>
      ))}
    </div>
  );
}

function SearchResults({
  results,
  query,
  menus,
}: {
  results: { places: RestaurantSummary[]; dishes: DishHit[]; loadingMenus: boolean };
  query: string;
  menus: Map<number, RestaurantMenu>;
}) {
  const { places, dishes, loadingMenus } = results;
  if (places.length === 0 && dishes.length === 0) {
    return loadingMenus ? (
      <div className="space-y-2 pt-2">
        <Skeleton className="h-16" />
        <Skeleton className="h-16" />
      </div>
    ) : (
      <EmptyState art="search" title={`Nothing called "${query.trim()}"`} body="Try a dish (\u201cpizza\u201d, \u201cfalafel\u201d) or a restaurant name." />
    );
  }
  return (
    <div className="space-y-6 pt-1" aria-live="polite">
      {places.length > 0 && (
        <section>
          <h2 className="text-label text-ink/55 mb-2">Restaurants</h2>
          <div className="rounded-card bg-surface shadow-card divide-y divide-ink/8 overflow-hidden">
            {places.map((r) => (
              <Link key={r.id} to={`/restaurants/${r.id}`} className="flex items-center gap-3 px-4 py-3 min-h-16 [@media(hover:hover)]:hover:bg-ink/[0.03]">
                <RestaurantAvatar name={r.name} imageUrl={r.image_url} size={44} />
                <span className="flex-1 min-w-0">
                  <span className="block font-semibold text-ink truncate">{r.name}</span>
                  <span className="block text-xs text-ink/55">{r.is_active ? "Open now" : "Closed now"}</span>
                </span>
                <IconChevron size={18} className="text-ink/30 rtl:rotate-180" />
              </Link>
            ))}
          </div>
        </section>
      )}
      {dishes.length > 0 && (
        <section>
          <h2 className="text-label text-ink/55 mb-2">
            Dishes <span className="tabular-nums text-ink/40">{dishes.length}</span>
          </h2>
          <div className="rounded-card bg-surface shadow-card divide-y divide-ink/8 overflow-hidden">
            {dishes.map((d) => (
              <Link
                key={`${d.restaurant.id}-${d.id}`}
                to={d.id > 0 ? `/restaurants/${d.restaurant.id}?dish=${d.id}` : `/restaurants/${d.restaurant.id}`}
                className={`flex items-center gap-3 px-4 py-3 min-h-16 [@media(hover:hover)]:hover:bg-ink/[0.03] ${d.restaurant.is_active ? "" : "opacity-60"}`}
              >
                <span className="flex-1 min-w-0">
                  <span className="block font-semibold text-ink truncate">{d.name}</span>
                  <span className="block text-xs text-ink/55 truncate">
                    {d.restaurant.name}
                    {!d.restaurant.is_active && " (closed)"}
                    {d.detail && <span className="text-ink/40"> — {d.detail}</span>}
                  </span>
                </span>
                <span className="text-price text-ink shrink-0">€{d.price}</span>
              </Link>
            ))}
          </div>
          {menus.size === 0 && <p className="text-xs text-ink/45 mt-2">Still loading menus…</p>}
        </section>
      )}
    </div>
  );
}
