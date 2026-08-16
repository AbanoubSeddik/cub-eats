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

/** `dark` picks a distinct tint/deep pair rather than reusing the light
 * one: the light pair is a pale pastel tint with dark text, which is the
 * right shape for a card sitting on a light page — but gradient-faded
 * into a dark surface (see RestaurantAvatar/RestaurantMenuScreen) it would
 * either wash out the dark theme with a bright corner, or (if the text
 * color stayed the same dark `deep`) go illegible wherever it happened to
 * sit over the dark end of the gradient. Dark mode instead gets a muted,
 * saturated *dark* tint with light text — reads as a proper dark-UI
 * accent card, not just an inverted light one. */
export function restaurantAccent(name: string, dark: boolean): RestaurantAccent {
  const hue = hashHue(name);
  if (dark) {
    return {
      tint: `hsl(${hue}, 38%, 20%)`,
      deep: `hsl(${hue}, 65%, 82%)`,
    };
  }
  return {
    tint: `hsl(${hue}, 62%, 94%)`,
    deep: `hsl(${hue}, 55%, 30%)`,
  };
}
