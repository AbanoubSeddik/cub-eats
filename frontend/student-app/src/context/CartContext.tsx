import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Bundle, MenuItem, RestaurantSummary } from "../lib/types";

export interface MenuItemCartLine {
  kind: "menu_item";
  menuItem: MenuItem;
  quantity: number;
  /** Free-text per-item customization, e.g. "no onions" — "" means none. */
  notes: string;
}

// A bundle is one sellable unit (see CLAUDE.md's "Bundle meals" section) —
// quantity multiplies the whole bundle, never its own constituents, and it
// doesn't carry its own notes (out of this feature's scope, matching the
// backend's OrderItem snapshot, which only freezes a bundle's own
// name/price/constituents, not per-order customization).
export interface BundleCartLine {
  kind: "bundle";
  bundle: Bundle;
  quantity: number;
}

export type CartLine = MenuItemCartLine | BundleCartLine;

/** Stable identity for a cart line regardless of kind. Menu item ids and
 * bundle ids are independent sequences (different DB tables) — a bare
 * numeric id alone could collide between the two, so every lookup/update
 * call site (React list keys, updateQuantity, updateNotes) uses one of
 * these prefixed ids instead of a raw id. */
export function menuItemLineId(menuItemId: number): string {
  return `menu_item_${menuItemId}`;
}
export function bundleLineId(bundleId: number): string {
  return `bundle_${bundleId}`;
}
export function cartLineId(line: CartLine): string {
  return line.kind === "bundle" ? bundleLineId(line.bundle.id) : menuItemLineId(line.menuItem.id);
}

// Just the identity fields the cart actually needs to snapshot (rendered
// in CartScreen's header, matched by id against RestaurantMenuScreen) —
// deliberately not the full RestaurantSummary, so is_active (only ever
// relevant live, not as a stored snapshot that could go stale) doesn't
// need to be threaded through every call site that builds one of these.
export type CartRestaurant = Pick<RestaurantSummary, "id" | "name" | "image_url">;

interface CartState {
  restaurant: CartRestaurant | null;
  lines: CartLine[];
}

interface CartContextValue extends CartState {
  totalCents: number;
  itemCount: number;
  /** Adds one unit of menuItem. Returns false (no-op) if the cart already
   * holds items from a different restaurant — the caller should confirm
   * with the user and call replaceRestaurant() first. `notes` only applies
   * when this call creates a brand-new line (the one-tap Add/swipe-to-add
   * path never passes it, so that flow is completely unaffected) — a
   * repeat call against an existing line just increments quantity and
   * leaves whatever note is already there untouched. */
  addItem: (restaurant: CartRestaurant, menuItem: MenuItem, notes?: string) => boolean;
  /** Adds one unit of a whole bundle — same cross-restaurant guard and
   * same one-tap-fast intent as addItem. */
  addBundle: (restaurant: CartRestaurant, bundle: Bundle) => boolean;
  updateQuantity: (lineId: string, quantity: number) => void;
  updateNotes: (lineId: string, notes: string) => void;
  replaceRestaurant: (restaurant: CartRestaurant) => void;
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

function lineUnitPrice(line: CartLine): string {
  return line.kind === "bundle" ? line.bundle.price : line.menuItem.price;
}

export function CartProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<CartState>(loadInitialState);
  // Mirrors `state`, but updated synchronously on every write (see commit()
  // below) instead of waiting for the next render. RestaurantMenuScreen's
  // "start new cart" confirm calls replaceRestaurant() immediately followed
  // by addItem()/addBundle() in the same handler; both functions are
  // recreated each render and close over that render's `state`, so without
  // this ref the mismatch guard would still see the pre-replace restaurant
  // and silently reject the very item that triggered the switch.
  const stateRef = useRef(state);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  }, [state]);

  const commit = (next: CartState) => {
    stateRef.current = next;
    setState(next);
  };

  const addItem = (restaurant: CartRestaurant, menuItem: MenuItem, notes?: string) => {
    const current = stateRef.current;
    if (current.restaurant && current.restaurant.id !== restaurant.id) {
      return false;
    }
    const existing = current.lines.find((line): line is MenuItemCartLine => line.kind === "menu_item" && line.menuItem.id === menuItem.id);
    const lines = existing
      ? current.lines.map((line) => (line === existing ? { ...line, quantity: line.quantity + 1 } : line))
      : [...current.lines, { kind: "menu_item" as const, menuItem, quantity: 1, notes: notes ?? "" }];
    commit({ restaurant, lines });
    return true;
  };

  const addBundle = (restaurant: CartRestaurant, bundle: Bundle) => {
    const current = stateRef.current;
    if (current.restaurant && current.restaurant.id !== restaurant.id) {
      return false;
    }
    const existing = current.lines.find((line): line is BundleCartLine => line.kind === "bundle" && line.bundle.id === bundle.id);
    const lines = existing
      ? current.lines.map((line) => (line === existing ? { ...line, quantity: line.quantity + 1 } : line))
      : [...current.lines, { kind: "bundle" as const, bundle, quantity: 1 }];
    commit({ restaurant, lines });
    return true;
  };

  const updateQuantity = (lineId: string, quantity: number) => {
    const current = stateRef.current;
    const lines =
      quantity <= 0
        ? current.lines.filter((line) => cartLineId(line) !== lineId)
        : current.lines.map((line) => (cartLineId(line) === lineId ? { ...line, quantity } : line));
    commit({ restaurant: lines.length > 0 ? current.restaurant : null, lines });
  };

  const updateNotes = (lineId: string, notes: string) => {
    const current = stateRef.current;
    const lines = current.lines.map((line) => (line.kind === "menu_item" && cartLineId(line) === lineId ? { ...line, notes } : line));
    commit({ ...current, lines });
  };

  const replaceRestaurant = (restaurant: CartRestaurant) => {
    commit({ restaurant, lines: [] });
  };

  const clear = () => commit({ restaurant: null, lines: [] });

  const totalCents = useMemo(
    () => state.lines.reduce((sum, line) => sum + Math.round(parseFloat(lineUnitPrice(line)) * 100) * line.quantity, 0),
    [state.lines],
  );
  const itemCount = useMemo(() => state.lines.reduce((sum, line) => sum + line.quantity, 0), [state.lines]);

  return (
    <CartContext.Provider
      value={{ ...state, totalCents, itemCount, addItem, addBundle, updateQuantity, updateNotes, replaceRestaurant, clear }}
    >
      {children}
    </CartContext.Provider>
  );
}

export function useCart() {
  const ctx = useContext(CartContext);
  if (!ctx) throw new Error("useCart must be used within a CartProvider");
  return ctx;
}
