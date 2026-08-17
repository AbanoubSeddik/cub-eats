import { useEffect, useState, type ReactNode } from "react";

interface SheetProps {
  open: boolean;
  onClose: () => void;
  title?: string;
  children: ReactNode;
}

const TRANSITION_MS = 220;

// Real bottom sheet: backdrop fade + slide-up, with a visual drag-handle
// affordance (not a functional swipe-to-dismiss gesture — that's a
// reasonable future addition, not required here). Meant to eventually
// replace the fixed-inset-0, non-animated modal in RestaurantMenuScreen —
// not wired in yet, this slice only builds it.
export function Sheet({ open, onClose, title, children }: SheetProps) {
  const [mounted, setMounted] = useState(open);
  const [entered, setEntered] = useState(false);

  useEffect(() => {
    if (open) {
      setMounted(true);
      const raf = requestAnimationFrame(() => setEntered(true));
      return () => cancelAnimationFrame(raf);
    }
    setEntered(false);
    const timeout = setTimeout(() => setMounted(false), TRANSITION_MS);
    return () => clearTimeout(timeout);
  }, [open]);

  if (!mounted) return null;

  return (
    <div className="fixed inset-0 z-40">
      <div
        onClick={onClose}
        className={`absolute inset-0 bg-graphene/40 transition-opacity ease-out ${entered ? "opacity-100" : "opacity-0"}`}
        style={{ transitionDuration: `${TRANSITION_MS}ms` }}
      />
      <div
        role="dialog"
        aria-modal="true"
        className={`absolute inset-x-0 bottom-0 rounded-t-sheet bg-surface shadow-sheet transition-transform ease-out ${entered ? "translate-y-0" : "translate-y-full"}`}
        style={{ transitionDuration: `${TRANSITION_MS}ms` }}
      >
        <div className="flex justify-center pt-2.5 pb-1">
          <div className="h-1.5 w-10 rounded-full bg-navy/15" />
        </div>
        {title && <h2 className="text-title text-navy px-page pt-2">{title}</h2>}
        {/* Sheet content sits flush with the bottom of the viewport (no
            further chrome below it), so it needs the same home-indicator
            clearance as the fixed bars above. */}
        <div className="px-page pt-3" style={{ paddingBottom: "max(var(--spacing-page), env(safe-area-inset-bottom))" }}>
          {children}
        </div>
      </div>
    </div>
  );
}
