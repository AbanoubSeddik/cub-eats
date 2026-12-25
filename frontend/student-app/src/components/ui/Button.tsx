import type { ButtonHTMLAttributes, ReactNode } from "react";

type ButtonVariant = "primary" | "secondary" | "ink" | "ghost" | "danger";
type ButtonSize = "lg" | "md" | "sm";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  fullWidth?: boolean;
  children: ReactNode;
}

// "Kitchen Ticket" buttons. Signal (primary) is the one action to tap next
// on a screen; secondary is a quiet surface pill; ink is the high-contrast
// alternative on paper; danger is for destructive confirms only.
const VARIANT_STYLES: Record<ButtonVariant, string> = {
  primary: "bg-signal text-on-signal shadow-signal disabled:shadow-none",
  secondary: "bg-surface text-ink shadow-[inset_0_0_0_1.5px_color-mix(in_srgb,var(--color-ink)_14%,transparent)]",
  ink: "bg-ink text-on-ink",
  ghost: "bg-transparent text-ink [@media(hover:hover)]:hover:bg-ink/5",
  danger: "bg-bad text-white dark:text-on-ink",
};

// Every size keeps a ≥44px tap target.
const SIZE_STYLES: Record<ButtonSize, string> = {
  lg: "min-h-14 px-7 text-[1.0625rem]",
  md: "min-h-12 px-6 text-base",
  sm: "min-h-11 px-4 text-sm",
};

export function Button({ variant = "primary", size = "md", fullWidth, children, className = "", ...props }: ButtonProps) {
  return (
    <button
      {...props}
      className={`pressable inline-flex items-center justify-center gap-2 rounded-full font-semibold tracking-[-0.01em] disabled:opacity-40 disabled:cursor-not-allowed ${VARIANT_STYLES[variant]} ${SIZE_STYLES[size]} ${fullWidth ? "w-full" : ""} ${className}`}
    >
      {children}
    </button>
  );
}
