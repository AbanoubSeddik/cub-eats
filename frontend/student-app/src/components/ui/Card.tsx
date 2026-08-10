import type { HTMLAttributes, ReactNode } from "react";

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  padded?: boolean;
}

// Real elevation, not the border-only "rounded-xl border bg-white p-4"
// pattern copy-pasted across every existing screen. className is additive
// (appended, not replacing) — needed once real usage showed up: list rows
// wanting a hover state, stacked cards wanting margin between them.
export function Card({ children, padded = true, className = "", ...props }: CardProps) {
  return (
    <div {...props} className={`rounded-card bg-white shadow-card ${padded ? "p-4" : ""} ${className}`}>
      {children}
    </div>
  );
}
