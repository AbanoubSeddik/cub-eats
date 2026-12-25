/** Deterministic per-restaurant visual identity, used whenever there's no
 * real photo (`image_url` null). Photos win whenever they exist (CLAUDE.md
 * Imagery policy); this is the fallback, and it has to look intentional —
 * like a printed label on a takeaway bag, not a "missing image" box.
 *
 * The restaurant's name hashes to a stable hue. From it we derive:
 *  - `tint`/`deep`: a soft background + same-hue text pair (kept for the
 *    small avatar and older callers),
 *  - `restaurantArt()`: a layered CSS "label" — a saturated base, a big
 *    plate circle and a diagonal stripe band — all gradients, no images,
 *    so it costs nothing on a slow connection.
 * Hues are nudged away from the signal violet band so a restaurant never
 * reads as a button.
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
  let hue = hash < 0 ? hash + 360 : hash;
  // Keep clear of the signal colour (≈250°).
  if (hue > 225 && hue < 275) hue = (hue + 60) % 360;
  return hue;
}

export function restaurantAccent(name: string, dark: boolean): RestaurantAccent {
  const hue = hashHue(name);
  if (dark) {
    return { tint: `hsl(${hue}, 34%, 22%)`, deep: `hsl(${hue}, 70%, 82%)` };
  }
  return { tint: `hsl(${hue}, 70%, 92%)`, deep: `hsl(${hue}, 60%, 26%)` };
}

export interface RestaurantArt {
  /** CSS `background` value. */
  background: string;
  /** Text colour that is AA on the art's base. */
  ink: string;
  /** Two-letter monogram ("Wok This Way" → "WT"). */
  monogram: string;
}

export function monogram(name: string): string {
  const words = name
    .replace(/[^\p{L}\p{N}\s]/gu, " ")
    .split(/\s+/)
    .filter(Boolean);
  if (words.length === 0) return "?";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return (words[0][0] + words[1][0]).toUpperCase();
}

export function restaurantArt(name: string, dark: boolean): RestaurantArt {
  const hue = hashHue(name);
  const second = (hue + 38) % 360;
  const base = dark ? `hsl(${hue}, 38%, 20%)` : `hsl(${hue}, 78%, 86%)`;
  const plate = dark ? `hsl(${second}, 45%, 28%)` : `hsl(${second}, 85%, 76%)`;
  const stripe = dark ? `hsla(${hue}, 60%, 70%, 0.10)` : `hsla(${hue}, 70%, 30%, 0.08)`;
  return {
    background: [
      `radial-gradient(circle at 82% 18%, ${plate} 0 26%, transparent 26.5%)`,
      `repeating-linear-gradient(135deg, ${stripe} 0 10px, transparent 10px 22px)`,
      base,
    ].join(", "),
    ink: dark ? `hsl(${hue}, 75%, 86%)` : `hsl(${hue}, 65%, 20%)`,
    monogram: monogram(name),
  };
}
