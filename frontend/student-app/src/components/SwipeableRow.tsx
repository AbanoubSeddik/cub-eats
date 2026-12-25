import { useRef, useState, type PointerEvent, type ReactNode } from "react";

interface SwipeableRowProps {
  /** Which way the row must be dragged to trigger the action. */
  direction: "left" | "right";
  actionColor: string;
  actionLabel: ReactNode;
  onTrigger: (rowElement: HTMLElement) => void;
  disabled?: boolean;
  /** Row lives inside a divided list (no own rounded corners). */
  flat?: boolean;
  children: ReactNode;
}

const TRIGGER_THRESHOLD = 72; // px of horizontal drag before onTrigger fires
const MAX_DRAG = 96; // px cap, so the row can't be dragged off-screen
const AXIS_LOCK_THRESHOLD = 8; // px of movement before committing to an axis

/** Additive swipe affordance for a list row — the existing tap controls
 * (Add button, quantity stepper, etc.) keep working unchanged; this is a
 * bonus shortcut layered on top, not a replacement.
 *
 * Pointer Events (not a gesture library — nothing already in package.json
 * covered this, and pulling one in for a single drag-to-trigger gesture
 * would be disproportionate). `touch-action: pan-y` on the draggable node
 * is what actually makes this coexist with vertical list scrolling: it
 * tells the browser "handle vertical touch-scrolling natively, hand
 * horizontal movement to JS instead" — the axis-lock logic below still
 * bails out on any early vertical intent, as a second line of defense
 * before the JS drag has visibly started.
 */
export function SwipeableRow({ direction, actionColor, actionLabel, onTrigger, disabled, flat, children }: SwipeableRowProps) {
  const [dragX, setDragX] = useState(0);
  const [dragging, setDragging] = useState(false);
  const rowRef = useRef<HTMLDivElement>(null);
  const startRef = useRef<{ x: number; y: number } | null>(null);
  const axisRef = useRef<"horizontal" | "vertical" | null>(null);

  const sign = direction === "right" ? 1 : -1;

  const handlePointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (disabled) return;
    startRef.current = { x: e.clientX, y: e.clientY };
    axisRef.current = null;
    setDragging(true);
  };

  const handlePointerMove = (e: PointerEvent<HTMLDivElement>) => {
    if (!startRef.current) return;
    const dx = e.clientX - startRef.current.x;
    const dy = e.clientY - startRef.current.y;

    if (axisRef.current === null) {
      if (Math.abs(dx) < AXIS_LOCK_THRESHOLD && Math.abs(dy) < AXIS_LOCK_THRESHOLD) return;
      axisRef.current = Math.abs(dx) > Math.abs(dy) ? "horizontal" : "vertical";
    }
    if (axisRef.current === "vertical") return; // let the page scroll natively

    e.currentTarget.setPointerCapture(e.pointerId);
    // Resist dragging the "wrong" way (e.g. left when swiping right-to-add)
    // instead of letting the row detach from the finger.
    const raw = dx * sign;
    const clamped = Math.max(0, Math.min(MAX_DRAG, raw));
    setDragX(clamped * sign);
  };

  const endDrag = () => {
    if (axisRef.current === "horizontal" && Math.abs(dragX) >= TRIGGER_THRESHOLD && rowRef.current) {
      onTrigger(rowRef.current);
    }
    setDragX(0);
    setDragging(false);
    startRef.current = null;
    axisRef.current = null;
  };

  return (
    <div className="relative">
      {/* Reveal layer — only actually visible once dragX moves the row off
          it, so it never shows through on a plain tap. */}
      <div
        className={`absolute inset-0 ${flat ? "" : "rounded-card"} flex items-center px-5 text-white font-semibold text-sm`}
        style={{ opacity: dragX !== 0 ? 1 : 0, backgroundColor: actionColor, justifyContent: direction === "right" ? "flex-start" : "flex-end" }}
        aria-hidden="true"
      >
        {actionLabel}
      </div>
      <div
        ref={rowRef}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        style={{
          transform: `translateX(${dragX}px)`,
          transition: dragging ? "none" : "transform 280ms var(--ease-spring)",
          touchAction: "pan-y",
        }}
      >
        {children}
      </div>
    </div>
  );
}
