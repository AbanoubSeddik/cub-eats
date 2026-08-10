import type { ReactNode } from "react";

interface BadgeProps {
  children: ReactNode;
  color: string; // any CSS color, e.g. "var(--color-healthy-green)"
}

// Ported from the student app's Slice A Badge — same tint/darken formula,
// so a status color reads the same way in both apps.
export function Badge({ children, color }: BadgeProps) {
  return (
    <span
      className="inline-flex items-center rounded-full px-2.5 py-1 text-status"
      style={{
        backgroundColor: `color-mix(in srgb, ${color} 16%, white)`,
        color: `color-mix(in srgb, ${color} 60%, black)`,
      }}
    >
      {children}
    </span>
  );
}
