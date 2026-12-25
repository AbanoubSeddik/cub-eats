// Loading placeholder with a light shimmer (transform-only, so it's cheap;
// stops under prefers-reduced-motion). Shapes mirror the real content so
// nothing jumps when data lands.
export function Skeleton({ className = "" }: { className?: string }) {
  return (
    <div aria-hidden="true" className={`relative overflow-hidden rounded-tile bg-sunken ${className}`}>
      <div className="absolute inset-0 animate-shimmer bg-[linear-gradient(90deg,transparent,color-mix(in_srgb,var(--color-surface)_55%,transparent),transparent)]" />
    </div>
  );
}
