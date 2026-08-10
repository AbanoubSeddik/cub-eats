import type { ReactNode } from "react";

interface BadgeProps {
  children: ReactNode;
  color: string; // any CSS color, e.g. "var(--color-healthy-green)"
}

// Generic semantic-colored pill. Background is a light tint of `color`;
// text is `color` darkened toward black rather than the raw token, since
// some tokens (Shiny Yellow especially) are too light-luminance to read as
// text at full brightness even on a pale tint. Keeps the hue clearly
// recognizable while staying legible for every token, without needing a
// per-color special case.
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
