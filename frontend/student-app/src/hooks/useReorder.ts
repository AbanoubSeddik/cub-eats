import { useState } from "react";
import { useCart } from "../context/CartContext";
import { api, ApiError } from "../lib/api";
import type { MenuItem } from "../lib/types";

/** A restaurant + a flat list of items to re-add, decoupled from
 * OrderHistoryEntry's shape so this same mechanism works for both a full
 * past order (history's Reorder button) and a single item (the "usual"
 * shortcut on RestaurantsScreen) — the underlying logic (live-menu
 * cross-reference, cross-restaurant-replace warning, cart populate) is
 * identical either way, just a different-length item list. */
export interface ReorderTarget {
  restaurantId: number;
  restaurantName: string;
  restaurantImageUrl: string | null;
  items: { menuItemId: number | null; name: string; quantity: number; notes: string | null }[];
}

interface ReorderPreview {
  target: ReorderTarget;
  matched: { item: MenuItem; quantity: number; notes: string | null }[];
  skipped: string[];
  replacesCart: boolean;
}

/** Shared reorder mechanism, extracted from OrderHistoryScreen so the
 * "usual" shortcut reuses it rather than reimplementing it. Each call site
 * gets its own hook instance/preview state — no shared global state needed,
 * same as any other useState-backed hook. */
export function useReorder() {
  const cart = useCart();
  const [preview, setPreview] = useState<ReorderPreview | null>(null);

  const startReorder = async (target: ReorderTarget): Promise<{ ok: true } | { ok: false; message: string }> => {
    try {
      const menu = await api.getRestaurantMenu(target.restaurantId);
      const availableById = new Map(menu.menu_items.filter((item) => item.is_available).map((item) => [item.id, item]));

      const matched: { item: MenuItem; quantity: number; notes: string | null }[] = [];
      const skipped: string[] = [];
      for (const line of target.items) {
        const liveItem = line.menuItemId !== null ? availableById.get(line.menuItemId) : undefined;
        if (liveItem) matched.push({ item: liveItem, quantity: line.quantity, notes: line.notes });
        else skipped.push(line.name);
      }

      if (matched.length === 0) {
        return { ok: false, message: "None of these items are available anymore." };
      }

      const replacesCart = cart.lines.length > 0 && cart.restaurant?.id !== target.restaurantId;
      setPreview({ target, matched, skipped, replacesCart });
      return { ok: true };
    } catch (err) {
      return { ok: false, message: err instanceof ApiError ? err.detail : "Couldn't check this restaurant's menu." };
    }
  };

  const confirmReorder = () => {
    if (!preview) return;
    const restaurant = {
      id: preview.target.restaurantId,
      name: preview.target.restaurantName,
      image_url: preview.target.restaurantImageUrl,
    };
    cart.replaceRestaurant(restaurant);
    for (const { item, quantity, notes } of preview.matched) {
      for (let i = 0; i < quantity; i++) cart.addItem(restaurant, item, notes ?? undefined);
    }
    setPreview(null);
  };

  const cancelReorder = () => setPreview(null);

  return { preview, startReorder, confirmReorder, cancelReorder };
}

export type { ReorderPreview };
