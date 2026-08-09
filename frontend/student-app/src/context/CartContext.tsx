import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { MenuItem, RestaurantSummary } from "../lib/types";

export interface CartLine {
  menuItem: MenuItem;
  quantity: number;
}

interface CartState {
  restaurant: RestaurantSummary | null;
  lines: CartLine[];
}

interface CartContextValue extends CartState {
  totalCents: number;
  itemCount: number;
  /** Adds one unit of menuItem. Returns false (no-op) if the cart already
   * holds items from a different restaurant — the caller should confirm
   * with the user and call replaceRestaurant() first. */
  addItem: (restaurant: RestaurantSummary, menuItem: MenuItem) => boolean;
  updateQuantity: (menuItemId: number, quantity: number) => void;
  replaceRestaurant: (restaurant: RestaurantSummary) => void;
  clear: () => void;
}

const STORAGE_KEY = "cubeats.cart";

const CartContext = createContext<CartContextValue | null>(null);

function loadInitialState(): CartState {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) return JSON.parse(raw) as CartState;
  } catch {
    // ignore corrupt storage
  }
  return { restaurant: null, lines: [] };
}

export function CartProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<CartState>(loadInitialState);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  }, [state]);

  const addItem = (restaurant: RestaurantSummary, menuItem: MenuItem) => {
    if (state.restaurant && state.restaurant.id !== restaurant.id) {
      return false;
    }
    setState((prev) => {
      const existing = prev.lines.find((line) => line.menuItem.id === menuItem.id);
      const lines = existing
        ? prev.lines.map((line) => (line.menuItem.id === menuItem.id ? { ...line, quantity: line.quantity + 1 } : line))
        : [...prev.lines, { menuItem, quantity: 1 }];
      return { restaurant, lines };
    });
    return true;
  };

  const updateQuantity = (menuItemId: number, quantity: number) => {
    setState((prev) => {
      const lines =
        quantity <= 0
          ? prev.lines.filter((line) => line.menuItem.id !== menuItemId)
          : prev.lines.map((line) => (line.menuItem.id === menuItemId ? { ...line, quantity } : line));
      return { restaurant: lines.length > 0 ? prev.restaurant : null, lines };
    });
  };

  const replaceRestaurant = (restaurant: RestaurantSummary) => {
    setState({ restaurant, lines: [] });
  };

  const clear = () => setState({ restaurant: null, lines: [] });

  const totalCents = useMemo(
    () => state.lines.reduce((sum, line) => sum + Math.round(parseFloat(line.menuItem.price) * 100) * line.quantity, 0),
    [state.lines],
  );
  const itemCount = useMemo(() => state.lines.reduce((sum, line) => sum + line.quantity, 0), [state.lines]);

  return (
    <CartContext.Provider value={{ ...state, totalCents, itemCount, addItem, updateQuantity, replaceRestaurant, clear }}>
      {children}
    </CartContext.Provider>
  );
}

export function useCart() {
  const ctx = useContext(CartContext);
  if (!ctx) throw new Error("useCart must be used within a CartProvider");
  return ctx;
}
