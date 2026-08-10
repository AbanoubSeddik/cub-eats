import { restaurantAccent } from "../lib/identity";

/** Renders the real photo when one exists; otherwise a deterministic
 * typographic identity plate (see lib/identity.ts) — never a fake/stock
 * image. This is the one conditional the whole "no photography yet" slice
 * hinges on: swap in `image_url` later and this starts rendering photos
 * automatically, no layout change needed. */
export function RestaurantAvatar({ name, imageUrl, size = 56 }: { name: string; imageUrl: string | null; size?: number }) {
  if (imageUrl) {
    return <img src={imageUrl} alt={name} style={{ width: size, height: size }} className="rounded-lg object-cover shrink-0" />;
  }

  const { tint, deep } = restaurantAccent(name);
  return (
    <div
      style={{ width: size, height: size, background: `linear-gradient(155deg, ${tint}, white)` }}
      className="rounded-lg flex items-center justify-center shrink-0"
    >
      <span style={{ color: deep, fontSize: size * 0.42 }} className="font-extrabold leading-none">
        {name[0]}
      </span>
    </div>
  );
}
