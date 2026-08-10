/** Deterministic per-restaurant visual identity, for when there's no real
 * photo (see CLAUDE.md: no AI-generated/stock photography — real photos or
 * a distinctive non-photographic identity, never a fake). Hashes the
 * restaurant's name into a stable hue, then renders a light tint +
 * darkened-same-hue text pair — the same "tint background / darkened text"
 * formula StatusChip already uses, so it reads as part of the same system
 * rather than a one-off.
 *
 * Deliberately not Navy, Mobility Blue, or any semantic/college color —
 * those are all reserved elsewhere per the color usage rules, so
 * per-restaurant identity gets its own procedurally-generated space.
 */
export interface RestaurantAccent {
  tint: string;
  deep: string;
}

function hashHue(input: string): number {
  let hash = 0;
  for (let i = 0; i < input.length; i++) {
    hash = (hash * 31 + input.charCodeAt(i)) % 360;
  }
  return hash < 0 ? hash + 360 : hash;
}

export function restaurantAccent(name: string): RestaurantAccent {
  const hue = hashHue(name);
  return {
    tint: `hsl(${hue}, 62%, 94%)`,
    deep: `hsl(${hue}, 55%, 30%)`,
  };
}
