import type { HTMLAttributes, ReactNode } from "react";

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  padded?: boolean;
  /** "raised" (default) = surface + soft shadow; "flat" = surface, no
   * shadow (for cards stacked inside a section); "ink" = the dark ticket
   * surface. */
  tone?: "raised" | "flat" | "ink";
}

const TONES = {
  raised: "bg-surface shadow-card",
  flat: "bg-surface",
  ink: "bg-ticket text-on-ticket",
};

export function Card({ children, padded = true, tone = "raised", className = "", ...props }: CardProps) {
  return (
    <div {...props} className={`rounded-card ${TONES[tone]} ${padded ? "p-4" : ""} ${className}`}>
      {children}
    </div>
  );
}
