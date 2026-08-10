import type { ButtonHTMLAttributes, ReactNode } from "react";

type ButtonVariant = "primary" | "secondary" | "danger";

interface ButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "className"> {
  variant?: ButtonVariant;
  fullWidth?: boolean;
  children: ReactNode;
}

// Ported from the student app's Slice A Button (primary/secondary), plus
// a `danger` variant this app actually needs: Refuse is a genuinely
// destructive action (CLAUDE.md — "Diversity Red: refused + destructive
// actions only"), and staff need to tell it apart from Accept at a
// glance, not read the label — a Navy-outline secondary wouldn't do
// that. Kept solid-filled like primary (not outline) per Slice E's
// "larger/higher-contrast Accept/Refuse buttons" — an outline would read
// as visually lighter-weight than Accept, undermining the two-fast-
// choices card grammar the queue depends on.
const VARIANT_STYLES: Record<ButtonVariant, string> = {
  primary: "bg-mobility-blue text-white hover:opacity-90 disabled:opacity-40",
  secondary: "bg-transparent text-navy border border-navy/25 hover:bg-navy/5 disabled:opacity-40",
  danger: "bg-diversity-red text-white hover:opacity-90 disabled:opacity-40",
};

// No `size` prop (unlike the student app's Button) — every button here
// is a full-width primary card action, sized generously on purpose so
// Accept/Refuse are unmistakable during a rush.
export function Button({ variant = "primary", fullWidth, children, ...props }: ButtonProps) {
  return (
    <button
      {...props}
      className={`inline-flex items-center justify-center gap-2 rounded-full font-semibold px-6 py-3 text-base transition-colors duration-150 ${VARIANT_STYLES[variant]} ${fullWidth ? "w-full" : ""}`}
    >
      {children}
    </button>
  );
}
