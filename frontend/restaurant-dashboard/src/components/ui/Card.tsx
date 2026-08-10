import type { HTMLAttributes, ReactNode } from "react";

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  padded?: boolean;
}

// Ported from the student app's Slice A Card (real elevation, not a flat
// border) — same shadow-card/rounded-card tokens. className is additive.
export function Card({ children, padded = true, className = "", ...props }: CardProps) {
  return (
    <div {...props} className={`rounded-card bg-white shadow-card ${padded ? "p-4" : ""} ${className}`}>
      {children}
    </div>
  );
}
