import type { ReactNode } from "react";

interface BadgeProps {
  children: ReactNode;
  /** Any CSS colour — the chip's text/dot colour. The background is a
   * translucent tint of it, so it works on both themes. Pass a text-safe
   * token (e.g. var(--color-ok), not a light fill). */
  color: string;
  dot?: boolean;
}

export function Badge({ children, color, dot }: BadgeProps) {
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-status whitespace-nowrap"
      style={{ backgroundColor: `color-mix(in srgb, ${color} 14%, transparent)`, color }}
    >
      {dot && <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: color }} />}
      {children}
    </span>
  );
}
