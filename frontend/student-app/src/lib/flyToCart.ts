import { haptic } from "./haptics";

/** Add-to-cart micro-interaction: a small signal-coloured "+1" token arcs
 * from the tapped control into the Cart tab (#cart-icon in Layout's dock),
 * where the count sticker then pops. Imperative DOM on purpose — a
 * fire-and-forget visual with no bearing on render output.
 *
 * The arc comes from animating X and Y on two nested elements with
 * different easings (X linear-ish, Y ease-in), which reads as a throw
 * rather than a straight slide. Skipped entirely under reduced motion
 * (the count sticker still updates). */
export function flyToCart(fromEl: HTMLElement) {
  haptic("tap");
  const cartEl = document.getElementById("cart-icon");
  if (!cartEl) return;
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;

  const fromRect = fromEl.getBoundingClientRect();
  const toRect = cartEl.getBoundingClientRect();
  const size = 26;
  const startX = fromRect.left + fromRect.width / 2 - size / 2;
  const startY = fromRect.top + fromRect.height / 2 - size / 2;
  const dx = toRect.left + toRect.width / 2 - size / 2 - startX;
  const dy = toRect.top + toRect.height / 2 - size / 2 - startY;
  const duration = 520;

  const outer = document.createElement("div");
  Object.assign(outer.style, {
    position: "fixed",
    left: `${startX}px`,
    top: `${startY}px`,
    zIndex: "100",
    pointerEvents: "none",
    transition: `transform ${duration}ms cubic-bezier(0.3, 0, 0.7, 1)`,
  });
  const token = document.createElement("div");
  token.textContent = "+1";
  Object.assign(token.style, {
    width: `${size}px`,
    height: `${size}px`,
    borderRadius: "9999px",
    backgroundColor: "var(--color-signal)",
    color: "#fff",
    font: "700 11px/26px var(--font-sans)",
    textAlign: "center",
    boxShadow: "var(--shadow-signal)",
    transition: `transform ${duration}ms cubic-bezier(0.55, -0.35, 0.8, 0.6), opacity 160ms ease-in ${duration - 160}ms`,
  });
  outer.appendChild(token);
  document.body.appendChild(outer);

  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      outer.style.transform = `translateX(${dx}px)`;
      token.style.transform = `translateY(${dy}px) scale(0.55)`;
      token.style.opacity = "0";
    });
  });

  setTimeout(() => outer.remove(), duration + 60);
}
