import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../lib/api";
import type { MenuItem, RestaurantMenu } from "../lib/types";
import { useCart } from "../context/CartContext";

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
    <div className="px-4 py-4 pb-28">
      <button onClick={() => navigate("/restaurants")} className="text-sm text-neutral-500 mb-2">
        &larr; All restaurants
      </button>

      {error && <p className="text-sm text-red-600">{error}</p>}
      {!menu && !error && <p className="text-sm text-neutral-400 py-6 text-center">Loading menu…</p>}

      {menu && (
        <>
          <h1 className="text-xl font-bold text-neutral-900 mb-4">{menu.name}</h1>

          {menu.menu_items.length === 0 && <p className="text-sm text-neutral-500">No items available right now.</p>}

          <div className="space-y-3">
            {menu.menu_items.map((item) => {
              const quantity = quantityFor(item.id);
              return (
                <div key={item.id} className="flex items-center justify-between rounded-xl border border-neutral-200 bg-white px-4 py-3">
                  <div>
                    <p className="font-medium text-neutral-900">{item.name}</p>
                    <p className="text-sm text-neutral-500">&euro;{item.price}</p>
                  </div>

                  {quantity === 0 ? (
                    <button
                      onClick={() => handleAdd(item)}
                      className="px-3 py-1.5 rounded-full text-sm font-semibold bg-brand text-white hover:opacity-90"
                    >
                      Add
                    </button>
                  ) : (
                    <div className="flex items-center gap-3">
                      <button
                        onClick={() => cart.updateQuantity(item.id, quantity - 1)}
                        className="h-8 w-8 rounded-full border border-neutral-300 text-neutral-600 flex items-center justify-center hover:bg-neutral-100"
                        aria-label="Decrease quantity"
                      >
                        −
                      </button>
                      <span className="w-4 text-center font-medium">{quantity}</span>
                      <button
                        onClick={() => handleAdd(item)}
                        className="h-8 w-8 rounded-full border border-neutral-300 text-neutral-600 flex items-center justify-center hover:bg-neutral-100"
                        aria-label="Increase quantity"
                      >
                        +
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}

      {pendingItem && (
        <div className="fixed inset-0 z-30 flex items-end sm:items-center justify-center bg-black/40 px-4">
          <div className="w-full max-w-sm rounded-2xl bg-white p-5">
            <p className="font-semibold text-neutral-900 mb-1">Start a new cart?</p>
            <p className="text-sm text-neutral-600 mb-4">
              Your cart has items from {cart.restaurant?.name}. Adding from {menu?.name} will clear it.
            </p>
            <div className="flex gap-2">
              <button
                onClick={() => setPendingItem(null)}
                className="flex-1 py-2 rounded-full border border-neutral-300 font-medium text-neutral-700"
              >
                Cancel
              </button>
              <button onClick={confirmReplace} className="flex-1 py-2 rounded-full bg-brand text-white font-medium">
                Start new cart
              </button>
            </div>
          </div>
        </div>
      )}

      {cart.itemCount > 0 && cart.restaurant?.id === restaurantId && (
        <button
          onClick={() => navigate("/cart")}
          className="fixed bottom-4 left-4 right-4 mx-auto max-w-2xl bg-brand text-white rounded-full py-3.5 font-semibold shadow-lg flex items-center justify-between px-6"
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
