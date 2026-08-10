import type { ButtonHTMLAttributes, ReactNode } from "react";

type ButtonVariant = "primary" | "secondary";
type ButtonSize = "md" | "sm";

interface ButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "className"> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  fullWidth?: boolean;
  children: ReactNode;
}

// Mobility Blue is reserved for the primary action only (CLAUDE.md color
// rules) — secondary is a Navy outline, never filled, so a screen with
// both never has two competing "loud" buttons.
const VARIANT_STYLES: Record<ButtonVariant, string> = {
  primary: "bg-mobility-blue text-white hover:opacity-90 disabled:opacity-40",
  secondary: "bg-transparent text-navy border border-navy/25 hover:bg-navy/5 disabled:opacity-40",
};

// sm added for inline per-row actions (e.g. a menu item's Add button) that
// can't take the full CTA padding — md is the original, unchanged default.
const SIZE_STYLES: Record<ButtonSize, string> = {
  md: "px-6 py-3.5 text-base",
  sm: "px-4 py-1.5 text-sm",
};

export function Button({ variant = "primary", size = "md", fullWidth, children, ...props }: ButtonProps) {
  return (
    <button
      {...props}
      className={`inline-flex items-center justify-center gap-2 rounded-full font-semibold transition-colors duration-150 ${VARIANT_STYLES[variant]} ${SIZE_STYLES[size]} ${fullWidth ? "w-full" : ""}`}
    >
      {children}
    </button>
  );
}
