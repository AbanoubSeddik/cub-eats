/** The one moment CLAUDE.md calls out for real visual weight — the student
 * needs to physically act (go outside/downstairs), so this is deliberately
 * larger and higher-contrast than the routine RouteProgress update. Entrance
 * animation is defined once in index.css (`route-banner-in` keyframes). */
export function OutForDeliveryBanner({ dropOffLabel }: { dropOffLabel: string }) {
  return (
    <div className="mb-sm rounded-card bg-healthy-green px-5 py-6 text-center shadow-card animate-[route-banner-in_320ms_ease-out]">
      <p className="text-title text-white mb-1">Out for delivery</p>
      <p className="text-sm text-white/90">Head to {dropOffLabel} now — it's on the way.</p>
    </div>
  );
}
