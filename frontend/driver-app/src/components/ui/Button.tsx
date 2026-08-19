import type { ButtonHTMLAttributes, ReactNode } from "react";

type ButtonVariant = "primary" | "secondary" | "success";

interface ButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "className"> {
  variant?: ButtonVariant;
  fullWidth?: boolean;
  children: ReactNode;
}

// Ported from the other two apps' Button, but sized up further still —
// this one's tap targets need to work one-handed, outdoors, possibly on a
// bike/scooter (see CLAUDE.md's Driver flow Stage 3). No `size` prop, same
// reasoning as the restaurant dashboard's Button: every button here is a
// primary card action, sized generously on purpose.
//
// `success` (Healthy Green) is deliberately its own variant, not a
// re-theme of `primary` — CLAUDE.md's color rules reserve Mobility Blue
// for "the primary CTA per screen" generically, and Healthy Green
// specifically for confirmed/out_for_delivery/delivered. The one place
// this app uses `success` is the "Delivered" action, which is exactly
// that status transition — everywhere else (e.g. the login screen) stays
// `primary`/Mobility Blue like the other two apps.
const VARIANT_STYLES: Record<ButtonVariant, string> = {
  primary: "bg-mobility-blue text-white hover:opacity-90 disabled:opacity-40",
  secondary: "bg-transparent text-navy border-2 border-navy/25 hover:bg-navy/5 disabled:opacity-40",
  success: "bg-healthy-green text-white hover:opacity-90 disabled:opacity-40",
};

export function Button({ variant = "primary", fullWidth, children, ...props }: ButtonProps) {
  return (
    <button
      {...props}
      className={`inline-flex items-center justify-center gap-2 rounded-full font-bold px-8 py-4 text-lg transition-colors duration-150 ${VARIANT_STYLES[variant]} ${fullWidth ? "w-full" : ""}`}
    >
      {children}
    </button>
  );
}
