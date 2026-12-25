import { restaurantArt } from "../lib/identity";
import { useTheme } from "../context/ThemeContext";

/** The real photo when one exists; otherwise the restaurant's generated
 * "label" art (lib/identity.ts) with its monogram. */
export function RestaurantAvatar({ name, imageUrl, size = 56 }: { name: string; imageUrl: string | null; size?: number }) {
  const { theme } = useTheme();
  if (imageUrl) {
    return <img src={imageUrl} alt="" style={{ width: size, height: size }} className="rounded-tile object-cover shrink-0" loading="lazy" />;
  }
  const art = restaurantArt(name, theme === "dark");
  return (
    <div
      aria-hidden="true"
      style={{ width: size, height: size, background: art.background }}
      className="rounded-tile flex items-center justify-center shrink-0"
    >
      <span style={{ color: art.ink, fontSize: size * 0.36 }} className="font-extrabold tracking-[-0.04em] leading-none">
        {art.monogram}
      </span>
    </div>
  );
}

/** Wide cover for cards and the menu hero: photo, or the label art with a
 * huge cropped monogram bleeding off the corner. */
export function RestaurantCover({ name, imageUrl, className = "" }: { name: string; imageUrl: string | null; className?: string }) {
  const { theme } = useTheme();
  if (imageUrl) {
    return <img src={imageUrl} alt="" loading="lazy" className={`h-full w-full object-cover ${className}`} />;
  }
  const art = restaurantArt(name, theme === "dark");
  return (
    <div aria-hidden="true" className={`relative h-full w-full overflow-hidden ${className}`} style={{ background: art.background }}>
      <span
        className="absolute -bottom-[0.18em] start-3 font-black leading-none tracking-[-0.06em] select-none"
        style={{ color: art.ink, fontSize: "clamp(5rem, 30vw, 8.5rem)", opacity: 0.9 }}
      >
        {art.monogram}
      </span>
    </div>
  );
}
