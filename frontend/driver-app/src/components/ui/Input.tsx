import type { InputHTMLAttributes } from "react";

type InputProps = InputHTMLAttributes<HTMLInputElement>;

// Ported from the other two apps' Input — only actually needed here for
// the login screen's token field.
export function Input({ className = "", ...props }: InputProps) {
  return (
    <input
      {...props}
      className={`w-full rounded-input border border-navy/15 px-3.5 py-3 text-base text-graphene placeholder:text-graphene/40 focus:outline-none focus:ring-2 focus:ring-navy/30 focus:border-navy/30 ${className}`}
    />
  );
}
