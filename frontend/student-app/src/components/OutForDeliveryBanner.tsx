/** The one moment the student must physically act (go downstairs), so it
 * gets real weight: a full-width signal panel with the drop-off spelled
 * out. `etaLabel` stays hidden until the driver's first position arrives —
 * no fabricated number. */
export function OutForDeliveryBanner({ dropOffLabel, etaLabel }: { dropOffLabel: string; etaLabel?: string | null }) {
  return (
    <div className="mb-sm overflow-hidden rounded-card bg-signal text-on-signal px-5 py-5 shadow-signal animate-[route-banner-in_320ms_var(--ease-out)]">
      <div className="flex items-center gap-2 text-sm font-semibold text-white/85">
        <span className="h-2.5 w-2.5 rounded-full bg-sticker text-sticker animate-live" aria-hidden="true" />
        Out for delivery
      </div>
      <p className="mt-1 text-title">Head to {dropOffLabel} now</p>
      <p className="text-sm text-white/85">It's on the way{etaLabel ? "" : " — the driver will call when they're close."}</p>
      {etaLabel && <p className="mt-2 inline-flex rounded-full bg-white/15 px-3 py-1 text-sm font-bold tabular-nums">{etaLabel}</p>}
    </div>
  );
}
