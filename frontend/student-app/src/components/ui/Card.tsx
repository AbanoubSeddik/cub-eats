import type { HTMLAttributes, ReactNode } from "react";

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  padded?: boolean;
}

// Real elevation, not the border-only "rounded-xl border bg-white p-4"
// pattern copy-pasted across every existing screen. className is additive
// (appended, not replacing) — needed once real usage showed up: list rows
// wanting a hover state, stacked cards wanting margin between them.
// bg-surface (not literal white) is what makes cards flip to a dark
// elevated surface in dark mode — see index.css.
export function Card({ children, padded = true, className = "", ...props }: CardProps) {
  return (
    <div {...props} className={`rounded-card bg-surface shadow-card ${padded ? "p-4" : ""} ${className}`}>
      {children}
    </div>
  );
}
