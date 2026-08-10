/** Signature interaction #2 (CLAUDE.md): add-to-cart "short hop" — a small
 * dot flies from the tapped button toward the cart icon in the header,
 * replacing the previous instant/silent state change. Imperative DOM (not
 * React state) on purpose: this is a transient, fire-and-forget visual
 * effect with no bearing on render output, so it doesn't belong in
 * component state. Mobility Blue is the correct color here — this is
 * genuinely "in motion", the one case the color rules call out by name.
 *
 * Targets the cart icon via a fixed DOM id (Layout.tsx) rather than prop/
 * context plumbing across component trees — the simplest thing that works
 * for a single well-known target.
 */
export function flyToCart(fromEl: HTMLElement) {
  const cartEl = document.getElementById("cart-icon");
  if (!cartEl) return;

  const fromRect = fromEl.getBoundingClientRect();
  const toRect = cartEl.getBoundingClientRect();

  const dx = toRect.left + toRect.width / 2 - (fromRect.left + fromRect.width / 2);
  const dy = toRect.top + toRect.height / 2 - (fromRect.top + fromRect.height / 2);

  const dot = document.createElement("div");
  const size = 14;
  Object.assign(dot.style, {
    position: "fixed",
    left: `${fromRect.left + fromRect.width / 2 - size / 2}px`,
    top: `${fromRect.top + fromRect.height / 2 - size / 2}px`,
    width: `${size}px`,
    height: `${size}px`,
    borderRadius: "9999px",
    backgroundColor: "var(--color-mobility-blue)",
    zIndex: "100",
    pointerEvents: "none",
    transition: "transform 360ms cubic-bezier(0.3, 0, 0.6, 1), opacity 360ms ease-in",
    transform: "translate(0, 0) scale(1)",
    opacity: "1",
  });
  document.body.appendChild(dot);

  requestAnimationFrame(() => {
    dot.style.transform = `translate(${dx}px, ${dy}px) scale(0.25)`;
    dot.style.opacity = "0";
  });

  setTimeout(() => dot.remove(), 400);
}
