import type { OrderHistoryEntry } from "./types";

export interface UsualItem {
  menuItemId: number;
  itemName: string;
  restaurantId: number;
  restaurantName: string;
  restaurantImageUrl: string | null;
  restaurantIsActive: boolean;
  /** True for a genuine repeat pattern (ordered on >=2 separate occasions).
   * False for the single-data-point fallback (most recent item) — the
   * caller uses this to pick different copy ("Your usual" vs "Order
   * again"), since one order isn't really a "usual" yet. */
  isUsual: boolean;
}

/** "Usual" = the menu item that shows up across the most *distinct orders*
 * — not the highest summed quantity. Frequency here is meant to capture a
 * repeat habit ("you keep coming back to this"), not bulk-buying in a
 * single order (3x fries once shouldn't outrank 1x doner ordered on three
 * separate visits). Falls back to the most recent resolvable item — with
 * isUsual: false — when nothing has actually repeated yet (including the
 * simple case of only one order ever existing), per the explicit
 * instruction not to call a single data point a "usual".
 */
interface ItemFrequency {
  name: string;
  restaurantId: number;
  restaurantName: string;
  restaurantImageUrl: string | null;
  restaurantIsActive: boolean;
  orderIds: Set<number>;
}

export function computeUsual(orders: OrderHistoryEntry[]): UsualItem | null {
  if (orders.length === 0) return null;

  const counts = new Map<number, ItemFrequency>();

  for (const order of orders) {
    for (const item of order.items) {
      if (item.menu_item_id === null) continue; // item no longer exists on the live menu at all
      const existing = counts.get(item.menu_item_id);
      if (existing) {
        existing.orderIds.add(order.id);
      } else {
        counts.set(item.menu_item_id, {
          name: item.name,
          restaurantId: order.restaurant_id,
          restaurantName: order.restaurant_name,
          restaurantImageUrl: order.restaurant_image_url,
          restaurantIsActive: order.restaurant_is_active,
          orderIds: new Set([order.id]),
        });
      }
    }
  }

  let best: [number, ItemFrequency] | null = null;
  for (const entry of counts) {
    if (!best || entry[1].orderIds.size > best[1].orderIds.size) best = entry;
  }

  if (best && best[1].orderIds.size >= 2) {
    const [menuItemId, info] = best;
    return {
      menuItemId,
      itemName: info.name,
      restaurantId: info.restaurantId,
      restaurantName: info.restaurantName,
      restaurantImageUrl: info.restaurantImageUrl,
      restaurantIsActive: info.restaurantIsActive,
      isUsual: true,
    };
  }

  // No item has repeated across separate orders yet — fall back to the
  // most recent order's most recent resolvable item instead (orders is
  // already newest-first, matching Order.Meta.ordering).
  for (const order of orders) {
    for (const item of order.items) {
      if (item.menu_item_id === null) continue;
      return {
        menuItemId: item.menu_item_id,
        itemName: item.name,
        restaurantId: order.restaurant_id,
        restaurantName: order.restaurant_name,
        restaurantImageUrl: order.restaurant_image_url,
        restaurantIsActive: order.restaurant_is_active,
        isUsual: false,
      };
    }
  }

  return null;
}
