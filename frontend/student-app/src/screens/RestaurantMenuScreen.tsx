import { Fragment, useEffect, useMemo, useState, type MouseEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../lib/api";
import type { ActiveDeal, Bundle, MenuItem, RestaurantMenu } from "../lib/types";
import { useCart, bundleLineId, menuItemLineId } from "../context/CartContext";
import { Button, Card, Sheet } from "../components/ui";
import { restaurantAccent } from "../lib/identity";
import { flyToCart } from "../lib/flyToCart";
import { useTheme } from "../context/ThemeContext";
import { SwipeableRow } from "../components/SwipeableRow";
import { StartGroupSheet } from "../components/StartGroupSheet";

function dealDiscountLabel(deal: ActiveDeal): string {
  return deal.discount_type === "percentage" ? `${deal.discount_value}% off` : `€${deal.discount_value} off`;
}

// A pending add that was blocked by the cross-restaurant guard — either a
// plain menu item or a whole bundle, resolved the same way once the user
// confirms the "start new cart?" sheet.
type PendingAdd = { kind: "menu_item"; item: MenuItem } | { kind: "bundle"; bundle: Bundle };

export function RestaurantMenuScreen() {
  const { id } = useParams<{ id: string }>();
  const restaurantId = Number(id);
  const [menu, setMenu] = useState<RestaurantMenu | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pendingAdd, setPendingAdd] = useState<PendingAdd | null>(null);
  const [startingGroup, setStartingGroup] = useState(false);
  const cart = useCart();
  const navigate = useNavigate();

  useEffect(() => {
    setMenu(null);
    api
      .getRestaurantMenu(restaurantId)
      .then(setMenu)
      .catch(() => setError("Couldn't load this menu."));
  }, [restaurantId]);

  const { theme } = useTheme();
  const accent = useMemo(() => (menu ? restaurantAccent(menu.name, theme === "dark") : null), [menu, theme]);

  const quantityFor = (menuItemId: number) =>
    cart.restaurant?.id === restaurantId
      ? cart.lines.find((l) => l.kind === "menu_item" && l.menuItem.id === menuItemId)?.quantity ?? 0
      : 0;

  const bundleQuantityFor = (bundleId: number) =>
    cart.restaurant?.id === restaurantId
      ? cart.lines.find((l) => l.kind === "bundle" && l.bundle.id === bundleId)?.quantity ?? 0
      : 0;

  // Shared by both the tap "Add"/"+" buttons and the swipe-right shortcut
  // (SwipeableRow) — same cross-restaurant confirm + fly-to-cart animation
  // either way, just a different source element for the animation to
  // originate from.
  const performAdd = (menuItem: MenuItem, sourceEl: HTMLElement) => {
    if (!menu || !menu.is_active) return;
    const ok = cart.addItem({ id: menu.id, name: menu.name, image_url: menu.image_url }, menuItem);
    if (!ok) {
      setPendingAdd({ kind: "menu_item", item: menuItem });
      return;
    }
    flyToCart(sourceEl);
  };

  // Same one-tap-fast intent as performAdd — a bundle is added as a whole
  // unit in one tap, no re-opened picker (the picker only exists on the
  // restaurant dashboard, where the bundle is defined, not here).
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
    setPendingAdd(null);
  };

  return (
    <div className="px-page py-page pb-28">
      <button onClick={() => navigate("/restaurants")} className="text-sm text-navy/60 mb-2">
        &larr; All restaurants
      </button>

      {error && <p className="text-sm text-diversity-red">{error}</p>}
      {!menu && !error && <p className="text-sm text-navy/40 py-6 text-center">Loading menu…</p>}

      {menu && accent && (
        <>
          {/* Identity hero: photo when one exists (AI/stock now permitted
              per CLAUDE.md's Imagery policy reversal — this comment used to
              say otherwise), else the same typographic-plus-accent
              treatment as RestaurantAvatar, scaled up to Display size. A
              real photo gets more visual weight (taller) than the gradient
              fallback — giving photography real weight where it exists,
              not making the gradient placeholder loom larger than it
              should. */}
          {menu.image_url ? (
            <div className="relative mb-4 h-56 rounded-card overflow-hidden shadow-card">
              <img src={menu.image_url} alt={menu.name} className="absolute inset-0 h-full w-full object-cover" />
              <div className="absolute inset-0 bg-gradient-to-t from-graphene/70 to-transparent" />
              <h1 className="absolute bottom-3 left-4 right-4 text-display text-white">{menu.name}</h1>
            </div>
          ) : (
            <div className="mb-4 rounded-card px-5 py-7 shadow-card" style={{ background: `linear-gradient(155deg, ${accent.tint}, var(--color-surface))` }}>
              <h1 className="text-display" style={{ color: accent.deep }}>
                {menu.name}
              </h1>
            </div>
          )}

          {menu.description && <p className="-mt-1 mb-4 text-body text-graphene/70">{menu.description}</p>}

          {!menu.is_active && (
            <div className="mb-4 rounded-card bg-diversity-red/10 px-4 py-3 text-center">
              <p className="text-sm font-medium text-diversity-red">This restaurant is closed right now — ordering is unavailable.</p>
            </div>
          )}

          {/* Group order entry point — a plain secondary button, not a
              second Mobility Blue CTA (the sticky "View cart" bar owns
              that). Replaces "everyone post your order in the WhatsApp
              group and I'll collect it". */}
          {menu.is_active && (
            <div className="mb-4">
              <Button variant="secondary" fullWidth onClick={() => setStartingGroup(true)}>
                Order with friends
              </Button>
            </div>
          )}

          {/* Navy-tinted, not a semantic status color (those are reserved —
              see CLAUDE.md color rules) or Mobility Blue (reserved for the
              primary CTA/motion) — same "important but not semantic"
              treatment as the order note chip elsewhere in this app.
              Auto-applied at checkout, no code needed — this is purely a
              discovery signal so a student knows before adding anything to
              cart. */}
          {menu.active_deal && (
            <div className="mb-4 rounded-card bg-navy/8 px-4 py-3 flex items-center justify-between gap-2">
              <p className="text-sm font-semibold text-navy">{menu.active_deal.title}</p>
              <p className="text-sm font-medium text-navy/70">{dealDiscountLabel(menu.active_deal)}</p>
            </div>
          )}

          {/* Bundles get their own visual presence, distinct from
              individual items — a Label-scale "Bundle" tag plus a listing
              of what's included, since these are one fixed-price sellable
              unit, not just another menu row (see CartContext's
              BundleCartLine and CLAUDE.md's "Bundle meals" section). */}
          {menu.bundles.length > 0 && (
            <div className="mb-5">
              <h2 className="text-label text-navy/50 mb-2">Bundles</h2>
              <div className="space-y-sm">
                {menu.bundles.map((bundle) => {
                  const quantity = bundleQuantityFor(bundle.id);
                  return (
                    <Card key={bundle.id} className={`flex items-center gap-3 ${menu.is_active ? "" : "opacity-60"}`}>
                      {bundle.image_url && (
                        <img src={bundle.image_url} alt={bundle.name} className="h-16 w-16 rounded-lg object-cover shrink-0" />
                      )}
                      <div className="flex-1 min-w-0">
                        <p className="text-label text-navy/40">Bundle</p>
                        <p className="text-base font-medium text-navy">{bundle.name}</p>
                        <p className="text-xs text-navy/50 truncate">
                          {bundle.items.map((i) => `${i.quantity}× ${i.name}`).join(", ")}
                        </p>
                        <p className="text-price text-navy/70">&euro;{bundle.price}</p>
                      </div>

                      {!menu.is_active ? null : quantity === 0 ? (
                        <Button variant="secondary" size="sm" onClick={(e) => handleAddBundle(bundle, e)}>
                          Add
                        </Button>
                      ) : (
                        <div className="flex items-center gap-3 shrink-0">
                          <button
                            onClick={() => cart.updateQuantity(bundleLineId(bundle.id), quantity - 1)}
                            className="h-8 w-8 rounded-full border border-navy/20 text-navy flex items-center justify-center hover:bg-navy/5"
                            aria-label="Decrease quantity"
                          >
                            −
                          </button>
                          <span className="w-4 text-center font-medium text-navy">{quantity}</span>
                          <button
                            onClick={(e) => handleAddBundle(bundle, e)}
                            className="h-8 w-8 rounded-full border border-navy/20 text-navy flex items-center justify-center hover:bg-navy/5"
                            aria-label="Increase quantity"
                          >
                            +
                          </button>
                        </div>
                      )}
                    </Card>
                  );
                })}
              </div>
            </div>
          )}

          {menu.menu_items.length === 0 && <p className="text-sm text-navy/50">No items available right now.</p>}

          <div className="space-y-sm">
            {menu.menu_items.map((item, index) => {
              const quantity = quantityFor(item.id);
              // Items arrive in menu order (sort_order); a heading starts
              // each run of a new category. No categories -> no headings.
              const category = item.category ?? "";
              const startsCategory = category !== "" && category !== (menu.menu_items[index - 1]?.category ?? "");
              return (
                <Fragment key={item.id}>
                {startsCategory && (
                  <h3 className="text-label text-navy/60 pt-sm first:pt-0">{category}</h3>
                )}
                <SwipeableRow
                  direction="right"
                  actionColor="var(--color-mobility-blue)"
                  actionLabel="+ Add"
                  disabled={!menu.is_active}
                  onTrigger={(rowEl) => performAdd(item, rowEl)}
                >
                  <Card className={`flex items-center justify-between gap-3 ${menu.is_active ? "" : "opacity-60"}`}>
                    {/* Item rows stay type-forward (no fake placeholder box) —
                        a thumbnail only ever appears once image_url is real,
                        so nothing looks broken today. */}
                    {item.image_url && (
                      <img src={item.image_url} alt={item.name} className="h-16 w-16 rounded-lg object-cover shrink-0" />
                    )}
                    <div className="flex-1">
                      <p className="text-base font-medium text-navy">{item.name}</p>
                      {item.description && <p className="text-sm text-navy/60">{item.description}</p>}
                      <p className="text-price text-navy/70">&euro;{item.price}</p>
                    </div>

                    {!menu.is_active ? null : quantity === 0 ? (
                      <Button variant="secondary" size="sm" onClick={(e) => handleAdd(item, e)}>
                        Add
                      </Button>
                    ) : (
                      <div className="flex items-center gap-3">
                        <button
                          onClick={() => cart.updateQuantity(menuItemLineId(item.id), quantity - 1)}
                          className="h-8 w-8 rounded-full border border-navy/20 text-navy flex items-center justify-center hover:bg-navy/5"
                          aria-label="Decrease quantity"
                        >
                          −
                        </button>
                        <span className="w-4 text-center font-medium text-navy">{quantity}</span>
                        <button
                          onClick={(e) => handleAdd(item, e)}
                          className="h-8 w-8 rounded-full border border-navy/20 text-navy flex items-center justify-center hover:bg-navy/5"
                          aria-label="Increase quantity"
                        >
                          +
                        </button>
                      </div>
                    )}
                  </Card>
                </SwipeableRow>
                </Fragment>
              );
            })}
          </div>
        </>
      )}

      {menu && (
        <StartGroupSheet open={startingGroup} onClose={() => setStartingGroup(false)} restaurant={{ id: menu.id, name: menu.name }} />
      )}

      <Sheet open={!!pendingAdd} onClose={() => setPendingAdd(null)} title="Start a new cart?">
        <p className="text-body text-navy/70 mb-4">
          Your cart has items from {cart.restaurant?.name}. Adding from {menu?.name} will clear it.
        </p>
        <div className="flex gap-2">
          <Button variant="secondary" fullWidth onClick={() => setPendingAdd(null)}>
            Cancel
          </Button>
          <Button variant="primary" fullWidth onClick={confirmReplace}>
            Start new cart
          </Button>
        </div>
      </Sheet>

      {/* Distinct two-column layout (label left, "View cart" right) doesn't
          fit Button's centered-content signature, so it stays hand-styled —
          but retinted to the same Mobility Blue token as the primitive. */}
      {cart.itemCount > 0 && cart.restaurant?.id === restaurantId && (
        <button
          onClick={() => navigate("/cart")}
          // bottom-4 alone (16px) doesn't clear the home-indicator safe
          // area on notch/Dynamic-Island iPhones (~34pt) once the app owns
          // the full native screen — pad up to whichever is larger.
          style={{ bottom: "max(1rem, calc(env(safe-area-inset-bottom) + 0.5rem))" }}
          className="fixed left-4 right-4 mx-auto max-w-2xl bg-mobility-blue text-white rounded-full py-3.5 font-semibold shadow-lg flex items-center justify-between px-6"
        >
          <span>
            {cart.itemCount} item{cart.itemCount > 1 ? "s" : ""}
          </span>
          <span>View cart &rarr;</span>
        </button>
      )}
    </div>
  );
}
