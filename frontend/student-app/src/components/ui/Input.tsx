import type { InputHTMLAttributes } from "react";

type InputProps = InputHTMLAttributes<HTMLInputElement>;

// Sunken well, not an outlined box: reads as "a place to type" without
// adding another border to screens that already have cards. 16px text so
// iOS never zooms on focus. Focus = signal ring (see :focus-visible too).
export function Input({ className = "", ...props }: InputProps) {
  return (
    <input
      {...props}
      className={`w-full min-h-12 rounded-input bg-sunken px-4 py-3 text-base text-ink placeholder:text-ink/45 border border-transparent transition-[border-color,background-color] duration-150 focus:outline-none focus:bg-surface focus:border-signal focus:shadow-none ${className}`}
    />
  );
}
