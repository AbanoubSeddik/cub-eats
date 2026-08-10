import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../lib/api";
import type { MenuItem, RestaurantMenu } from "../lib/types";
import { useCart } from "../context/CartContext";
import { Button, Card, Sheet } from "../components/ui";

export function RestaurantMenuScreen() {
  const { id } = useParams<{ id: string }>();
  const restaurantId = Number(id);
  const [menu, setMenu] = useState<RestaurantMenu | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pendingItem, setPendingItem] = useState<MenuItem | null>(null);
  const cart = useCart();
  const navigate = useNavigate();

  useEffect(() => {
    setMenu(null);
    api
      .getRestaurantMenu(restaurantId)
      .then(setMenu)
      .catch(() => setError("Couldn't load this menu."));
  }, [restaurantId]);

  const quantityFor = (menuItemId: number) =>
    cart.restaurant?.id === restaurantId ? cart.lines.find((l) => l.menuItem.id === menuItemId)?.quantity ?? 0 : 0;

  const handleAdd = (menuItem: MenuItem) => {
    if (!menu) return;
    const ok = cart.addItem({ id: menu.id, name: menu.name }, menuItem);
    if (!ok) setPendingItem(menuItem);
  };

  const confirmReplace = () => {
    if (!menu || !pendingItem) return;
    cart.replaceRestaurant({ id: menu.id, name: menu.name });
    cart.addItem({ id: menu.id, name: menu.name }, pendingItem);
    setPendingItem(null);
  };

  return (
    <div className="px-page py-page pb-28">
      <button onClick={() => navigate("/restaurants")} className="text-sm text-navy/60 mb-2">
        &larr; All restaurants
      </button>

      {error && <p className="text-sm text-diversity-red">{error}</p>}
      {!menu && !error && <p className="text-sm text-navy/40 py-6 text-center">Loading menu…</p>}

      {menu && (
        <>
          <h1 className="text-title text-navy mb-4">{menu.name}</h1>

          {menu.menu_items.length === 0 && <p className="text-sm text-navy/50">No items available right now.</p>}

          <div className="space-y-sm">
            {menu.menu_items.map((item) => {
              const quantity = quantityFor(item.id);
              return (
                <Card key={item.id} className="flex items-center justify-between">
                  <div>
                    <p className="text-base font-medium text-navy">{item.name}</p>
                    <p className="text-price text-navy/70">&euro;{item.price}</p>
                  </div>

                  {quantity === 0 ? (
                    <Button variant="secondary" size="sm" onClick={() => handleAdd(item)}>
                      Add
                    </Button>
                  ) : (
                    <div className="flex items-center gap-3">
                      <button
                        onClick={() => cart.updateQuantity(item.id, quantity - 1)}
                        className="h-8 w-8 rounded-full border border-navy/20 text-navy flex items-center justify-center hover:bg-navy/5"
                        aria-label="Decrease quantity"
                      >
                        −
                      </button>
                      <span className="w-4 text-center font-medium text-navy">{quantity}</span>
                      <button
                        onClick={() => handleAdd(item)}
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
        </>
      )}

      <Sheet open={!!pendingItem} onClose={() => setPendingItem(null)} title="Start a new cart?">
        <p className="text-body text-navy/70 mb-4">
          Your cart has items from {cart.restaurant?.name}. Adding from {menu?.name} will clear it.
        </p>
        <div className="flex gap-2">
          <Button variant="secondary" fullWidth onClick={() => setPendingItem(null)}>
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
          className="fixed bottom-4 left-4 right-4 mx-auto max-w-2xl bg-mobility-blue text-white rounded-full py-3.5 font-semibold shadow-lg flex items-center justify-between px-6"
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
