import { useEffect, useRef, useState, type ReactNode } from "react";

interface SheetProps {
  open: boolean;
  onClose: () => void;
  title?: string;
  children: ReactNode;
}

const TRANSITION_MS = 260;

// Bottom sheet: backdrop fade + slide-up on the shared ease-out curve,
// drag-handle affordance, Escape closes, focus moves into the sheet.
export function Sheet({ open, onClose, title, children }: SheetProps) {
  const [mounted, setMounted] = useState(open);
  const [entered, setEntered] = useState(false);
  const panelRef = useRef<HTMLDivElement>(null);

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

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  useEffect(() => {
    if (entered) panelRef.current?.focus({ preventScroll: true });
  }, [entered]);

  if (!mounted) return null;

  return (
    <div className="fixed inset-0 z-50">
      <div
        onClick={onClose}
        className={`absolute inset-0 bg-graphene/55 transition-opacity ${entered ? "opacity-100" : "opacity-0"}`}
        style={{ transitionDuration: `${TRANSITION_MS}ms` }}
      />
      <div
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`absolute inset-x-0 bottom-0 mx-auto max-w-2xl max-h-[88vh] overflow-y-auto rounded-t-sheet bg-surface shadow-sheet transition-transform focus:outline-none ${
          entered ? "translate-y-0" : "translate-y-full"
        }`}
        style={{ transitionDuration: `${TRANSITION_MS}ms`, transitionTimingFunction: "var(--ease-out)" }}
      >
        <div className="flex justify-center pt-3 pb-1">
          <div className="h-1.5 w-11 rounded-full bg-ink/15" />
        </div>
        {title && <h2 className="text-title text-ink px-page pt-2">{title}</h2>}
        <div className="px-page pt-3" style={{ paddingBottom: "max(var(--spacing-page), env(safe-area-inset-bottom))" }}>
          {children}
        </div>
      </div>
    </div>
  );
}
