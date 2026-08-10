import type { InputHTMLAttributes } from "react";

type InputProps = InputHTMLAttributes<HTMLInputElement>;

// Smaller radius than Button on purpose (shape language: inputs read as
// subordinate containers, buttons read as actions). Focus ring is Navy,
// not Mobility Blue — Blue stays reserved for primary CTAs and motion.
// className is additive, same rationale as Card (e.g. the OTP code input
// needs tracking-widest).
export function Input({ className = "", ...props }: InputProps) {
  return (
    <input
      {...props}
      className={`w-full rounded-input border border-navy/15 px-3.5 py-3 text-base text-graphene placeholder:text-graphene/40 focus:outline-none focus:ring-2 focus:ring-navy/30 focus:border-navy/30 ${className}`}
    />
  );
}
