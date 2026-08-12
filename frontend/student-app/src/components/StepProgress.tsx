// Checkout's step indicator — a single short line that fills as you
// advance, not per-step dots. Same route-fill motif as RouteProgress
// (CLAUDE.md: a line filling in, not steps ticking off), just simpler:
// one continuous track instead of separate waypoint segments, since
// checkout steps aren't discrete real-world events the way order states
// are. Mobility Blue for the fill — this is genuinely "in motion"
// (progress through an active flow), the one case the color rules
// reserve it for outside the primary CTA.
export function StepProgress({ currentStep, totalSteps }: { currentStep: number; totalSteps: number }) {
  const fillPercent = ((currentStep + 1) / totalSteps) * 100;
  return (
    <div className="h-1 w-full rounded-full bg-navy/10 overflow-hidden">
      <div
        className="h-full rounded-full bg-mobility-blue transition-[width] duration-[280ms] ease-out"
        style={{ width: `${fillPercent}%` }}
      />
    </div>
  );
}
