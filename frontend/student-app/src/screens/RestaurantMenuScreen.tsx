import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import type { ActiveDeal, Bundle, MenuItem, RestaurantMenu } from "../lib/types";
import { useCart, bundleLineId, menuItemLineId } from "../context/CartContext";
import { Badge, Button, Chip, Sheet, Skeleton } from "../components/ui";
import { flyToCart } from "../lib/flyToCart";
import { formatCents } from "../lib/money";
import { SwipeableRow } from "../components/SwipeableRow";
import { StartGroupSheet } from "../components/StartGroupSheet";
import { RestaurantCover } from "../components/RestaurantAvatar";
import { QuantityStepper } from "../components/QuantityStepper";
import { EmptyState } from "../components/EmptyState";
import { IconBack, IconBag, IconUsers } from "../components/icons";
import { haptic } from "../lib/haptics";

function dealDiscountLabel(deal: ActiveDeal): string {
  return deal.discount_type === "percentage" ? `${Number(deal.discount_value)}% off` : `€${deal.discount_value} off`;
}

const endsFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Berlin", weekday: "short", hour: "2-digit", minute: "2-digit" });

// A pending add that was blocked by the cross-restaurant guard — either a
// plain menu item or a whole bundle, resolved the same way once the user
// confirms the "start new cart?" sheet.
type PendingAdd = { kind: "menu_item"; item: MenuItem } | { kind: "bundle"; bundle: Bundle };

interface Section {
  key: string;
  title: string | null;
  items: MenuItem[];
}

/** Groups menu items into sections by their optional `category` (in
 * first-seen order, items sorted by `sort_order` when present). With no
 * categories at all it's one untitled section — today's flat menu. */
function sectionsFor(items: MenuItem[]): Section[] {
  const order: string[] = [];
  const byKey = new Map<string, MenuItem[]>();
  for (const item of items) {
    const key = item.category?.trim() || "";
    if (!byKey.has(key)) {
      byKey.set(key, []);
      order.push(key);
    }
    byKey.get(key)!.push(item);
  }
  const anyTitled = order.some((k) => k !== "");
  // Uncategorised items go last under "More" once other sections exist.
  order.sort((a, b) => (a === "" ? 1 : 0) - (b === "" ? 1 : 0));
  return order.map((key) => ({
    key: key || "__more",
    title: key || (anyTitled ? "More" : null),
    items: [...byKey.get(key)!].sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0)),
  }));
}

export function RestaurantMenuScreen() {
  const { id } = useParams<{ id: string }>();
  const restaurantId = Number(id);
  const [searchParams] = useSearchParams();
  const focusDish = Number(searchParams.get("dish")) || null;
  const [menu, setMenu] = useState<RestaurantMenu | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pendingAdd, setPendingAdd] = useState<PendingAdd | null>(null);
  const [startingGroup, setStartingGroup] = useState(false);
  const [highlight, setHighlight] = useState<number | null>(null);
  const sectionRefs = useRef(new Map<string, HTMLElement>());
  const cart = useCart();
  const navigate = useNavigate();

  useEffect(() => {
    setMenu(null);
    api
      .getRestaurantMenu(restaurantId)
      .then(setMenu)
      .catch(() => setError("Couldn't load this menu."));
  }, [restaurantId]);

  const sections = useMemo(() => (menu ? sectionsFor(menu.menu_items) : []), [menu]);

  // Arriving from a Home search result: bring that dish into view and
  // flash it once.
  useEffect(() => {
    if (!menu || !focusDish) return;
    const el = document.getElementById(`dish-${focusDish}`);
    if (!el) return;
    el.scrollIntoView({ block: "center", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    setHighlight(focusDish);
    const t = setTimeout(() => setHighlight(null), 1600);
    return () => clearTimeout(t);
  }, [menu, focusDish]);

  const quantityFor = (menuItemId: number) =>
    cart.restaurant?.id === restaurantId
      ? cart.lines.find((l) => l.kind === "menu_item" && l.menuItem.id === menuItemId)?.quantity ?? 0
      : 0;

  const bundleQuantityFor = (bundleId: number) =>
    cart.restaurant?.id === restaurantId
      ? cart.lines.find((l) => l.kind === "bundle" && l.bundle.id === bundleId)?.quantity ?? 0
      : 0;

  // Shared by the tap "+" buttons and the swipe-right shortcut
  // (SwipeableRow) — same cross-restaurant confirm + fly-to-cart animation
  // either way, just a different source element for the animation.
  const performAdd = (menuItem: MenuItem, sourceEl: HTMLElement) => {
    if (!menu || !menu.is_active) return;
    const ok = cart.addItem({ id: menu.id, name: menu.name, image_url: menu.image_url }, menuItem);
    if (!ok) {
      setPendingAdd({ kind: "menu_item", item: menuItem });
      return;
    }
    flyToCart(sourceEl);
  };

  // A bundle is added as a whole unit in one tap.
  const performAddBundle = (bundle: Bundle, sourceEl: HTMLElement) => {
    if (!menu || !menu.is_active) return;
    const ok = cart.addBundle({ id: menu.id, name: menu.name, image_url: menu.image_url }, bundle);
    if (!ok) {
      setPendingAdd({ kind: "bundle", bundle });
      return;
    }
    flyToCart(sourceEl);
  };

  const handleAdd = (menuItem: MenuItem, event: MouseEvent<HTMLButtonElement>) => performAdd(menuItem, event.currentTarget);
  const handleAddBundle = (bundle: Bundle, event: MouseEvent<HTMLButtonElement>) => performAddBundle(bundle, event.currentTarget);

  const confirmReplace = () => {
    if (!menu || !pendingAdd) return;
    const restaurant = { id: menu.id, name: menu.name, image_url: menu.image_url };
    cart.replaceRestaurant(restaurant);
    if (pendingAdd.kind === "bundle") cart.addBundle(restaurant, pendingAdd.bundle);
    else cart.addItem(restaurant, pendingAdd.item);
    haptic("success");
    setPendingAdd(null);
  };

  const jumpTo = (key: string) => {
    const el = sectionRefs.current.get(key);
    if (!el) return;
    const top = el.getBoundingClientRect().top + window.scrollY - 140;
    window.scrollTo({ top, behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  };

  const titledSections = sections.filter((s) => s.title);
  const showCartBar = cart.itemCount > 0 && cart.restaurant?.id === restaurantId;

  return (
    <div className={`pb-8 ${showCartBar ? "pb-28" : ""}`}>
      {error && (
        <div className="px-page pt-4">
          <EmptyState
            title="Couldn't load this menu"
            body="Check your connection and try again."
            action={
              <Button variant="secondary" size="sm" onClick={() => navigate("/restaurants")}>
                Back to restaurants
              </Button>
            }
          />
        </div>
      )}

      {!menu && !error && (
        <div className="px-page pt-2 space-y-4" aria-busy="true" aria-label="Loading menu">
          <Skeleton className="h-52 rounded-card" />
          <Skeleton className="h-8 w-3/5" />
          <Skeleton className="h-24 rounded-card" />
          <Skeleton className="h-24 rounded-card" />
        </div>
      )}

      {menu && (
        <>
          {/* Hero: photo (or generated label art) with the name on a
              surface panel that overlaps it — readable over any image. */}
          <div className="px-page pt-1">
            <div className="relative h-52 rounded-card overflow-hidden shadow-card">
              <RestaurantCover name={menu.name} imageUrl={menu.image_url} />
              <button
                onClick={() => navigate("/restaurants")}
                aria-label="All restaurants"
                className="pressable absolute top-3 start-3 h-11 w-11 rounded-full bg-surface/95 text-ink shadow-card flex items-center justify-center"
              >
                <IconBack size={20} className="rtl:rotate-180" />
              </button>

            </div>

            <div className="relative -mt-10 mx-3 rounded-card bg-surface shadow-lift px-5 pt-4 pb-5 animate-rise">
              <div className="flex items-start justify-between gap-3">
                <h1 className="text-title text-ink">{menu.name}</h1>
                {menu.is_active ? (
                  <Badge color="var(--color-ok)" dot>
                    Open
                  </Badge>
                ) : (
                  <Badge color="var(--color-bad)" dot>
                    Closed
                  </Badge>
                )}
              </div>
              {menu.description && <p className="mt-1 text-sm text-ink/65">{menu.description}</p>}
              {menu.is_active ? (
                <Button variant="secondary" size="sm" fullWidth className="mt-4" onClick={() => setStartingGroup(true)}>
                  <IconUsers size={18} />
                  Order with friends
                </Button>
              ) : (
                <p className="mt-3 text-sm font-medium text-bad">Closed right now — you can look, but ordering is paused.</p>
              )}
            </div>
          </div>

          {/* Deal: the sticker on the bag. Auto-applied at checkout, so it's
              a discovery signal only — no code to copy. */}
          {menu.active_deal && (
            <div className="mx-page mt-4 flex items-center gap-3 rounded-card bg-sticker text-on-sticker px-4 py-3">
              <span className="text-[1.375rem] font-black tracking-[-0.04em] leading-none">{dealDiscountLabel(menu.active_deal)}</span>
              <span className="flex-1 min-w-0">
                <span className="block text-sm font-bold truncate">{menu.active_deal.title}</span>
                <span className="block text-xs opacity-75">Applied automatically, until {endsFmt.format(new Date(menu.active_deal.ends_at))}</span>
              </span>
            </div>
          )}

          {/* Section jump chips — only once the menu actually has sections. */}
          {titledSections.length > 1 && (
            <div className="sticky top-[calc(4rem+env(safe-area-inset-top))] z-20 bg-paper mt-3 py-2.5">
              <div className="px-page flex gap-2 overflow-x-auto no-scrollbar" role="navigation" aria-label="Menu sections">
                {menu.bundles.length > 0 && (
                  <Chip selected={false} onClick={() => jumpTo("__combos")}>
                    Combos
                  </Chip>
                )}
                {titledSections.map((s) => (
                  <Chip key={s.key} selected={false} onClick={() => jumpTo(s.key)}>
                    {s.title}
                  </Chip>
                ))}
              </div>
            </div>
          )}

          <div className="px-page">
            {/* Bundles: fixed-price combos, one sellable unit each — shown
                as their own row style with what's inside. */}
            {menu.bundles.length > 0 && (
              <section
                className="mt-6"
                ref={(el) => {
                  if (el) sectionRefs.current.set("__combos", el);
                }}
              >
                <h2 className="text-headline text-ink mb-2.5">Combos</h2>
                <div className="grid gap-3">
                  {menu.bundles.map((bundle) => (
                    <div
                      key={bundle.id}
                      className={`flex items-center gap-3 rounded-card bg-ticket text-on-ticket p-3.5 ${menu.is_active ? "" : "opacity-60"}`}
                    >
                      {bundle.image_url && <img src={bundle.image_url} alt="" loading="lazy" className="h-16 w-16 rounded-tile object-cover shrink-0" />}
                      <div className="flex-1 min-w-0">
                        <p className="font-semibold">{bundle.name}</p>
                        <p className="text-xs text-on-ticket/65 line-clamp-2">{bundle.items.map((i) => `${i.quantity}× ${i.name}`).join(", ")}</p>
                        <p className="mt-1 text-price text-sticker">€{bundle.price}</p>
                      </div>
                      {menu.is_active && (
                        <QuantityStepper
                          label={bundle.name}
                          quantity={bundleQuantityFor(bundle.id)}
                          onIncrement={(e) => handleAddBundle(bundle, e)}
                          onDecrement={() => cart.updateQuantity(bundleLineId(bundle.id), bundleQuantityFor(bundle.id) - 1)}
                        />
                      )}
                    </div>
                  ))}
                </div>
              </section>
            )}

            {menu.menu_items.length === 0 && <EmptyState title="Nothing on the menu right now" body="Check back a bit later." />}

            {sections.map((section) => (
              <section
                key={section.key}
                className="mt-6"
                ref={(el) => {
                  if (el) sectionRefs.current.set(section.key, el);
                }}
              >
                {section.title && <h2 className="text-headline text-ink mb-2.5">{section.title}</h2>}
                <div className="rounded-card bg-surface shadow-card overflow-hidden divide-y divide-ink/8">
                  {section.items.map((item) => {
                    const quantity = quantityFor(item.id);
                    return (
                      <SwipeableRow
                        key={item.id}
                        direction="right"
                        actionColor="var(--color-signal)"
                        actionLabel="+ Add"
                        disabled={!menu.is_active}
                        onTrigger={(rowEl) => performAdd(item, rowEl)}
                        flat
                      >
                        <div
                          id={`dish-${item.id}`}
                          className={`flex items-center gap-3 bg-surface px-4 py-3.5 min-h-[4.5rem] transition-[background-color] duration-500 ${
                            highlight === item.id ? "bg-signal-soft" : ""
                          } ${menu.is_active ? "" : "opacity-60"}`}
                        >
                          <div className="flex-1 min-w-0">
                            <p className="font-semibold text-ink">{item.name}</p>
                            {item.description && <p className="text-sm text-ink/60 line-clamp-2">{item.description}</p>}
                            <p className="mt-0.5 text-price text-ink/80">€{item.price}</p>
                          </div>
                          {item.image_url && (
                            <img src={item.image_url} alt="" loading="lazy" className="h-[4.5rem] w-[4.5rem] rounded-tile object-cover shrink-0" />
                          )}
                          {menu.is_active && (
                            <QuantityStepper
                              label={item.name}
                              quantity={quantity}
                              onIncrement={(e) => handleAdd(item, e)}
                              onDecrement={() => cart.updateQuantity(menuItemLineId(item.id), quantity - 1)}
                            />
                          )}
                        </div>
                      </SwipeableRow>
                    );
                  })}
                </div>
              </section>
            ))}
            {menu.is_active && menu.menu_items.length > 0 && (
              <p className="mt-4 text-center text-xs text-ink/45">Tip: swipe a dish right to add it.</p>
            )}
          </div>
        </>
      )}

      {menu && (
        <StartGroupSheet open={startingGroup} onClose={() => setStartingGroup(false)} restaurant={{ id: menu.id, name: menu.name }} />
      )}

      <Sheet open={!!pendingAdd} onClose={() => setPendingAdd(null)} title="Start a new cart?">
        <p className="text-body text-ink/70 mb-4">
          Your cart has items from {cart.restaurant?.name}. Adding from {menu?.name} will clear it.
        </p>
        <div className="flex gap-2">
          <Button variant="secondary" fullWidth onClick={() => setPendingAdd(null)}>
            Keep my cart
          </Button>
          <Button variant="primary" fullWidth onClick={confirmReplace}>
            Start new cart
          </Button>
        </div>
      </Sheet>

      {/* Sticky cart bar, floating just above the tab dock. */}
      {showCartBar && (
        <div className="fixed inset-x-0 z-30 mx-auto max-w-2xl px-page" style={{ bottom: "calc(var(--dock-space) + 0.25rem)" }}>
          <button
            onClick={() => navigate("/cart")}
            className="pressable w-full min-h-14 rounded-full bg-signal text-on-signal shadow-signal flex items-center gap-3 ps-2 pe-5 font-semibold animate-rise"
          >
            <span className="relative h-10 w-10 rounded-full bg-white/15 flex items-center justify-center">
              <IconBag size={20} />
              <span key={cart.itemCount} className="absolute -top-1 -end-1 min-w-5 h-5 px-1 rounded-full bg-sticker text-on-sticker text-[0.6875rem] leading-5 font-bold tabular-nums animate-pop">
                {cart.itemCount}
              </span>
            </span>
            <span className="flex-1 text-start">View cart</span>
            <span className="text-price">€{formatCents(cart.totalCents)}</span>
          </button>
        </div>
      )}
    </div>
  );
}
