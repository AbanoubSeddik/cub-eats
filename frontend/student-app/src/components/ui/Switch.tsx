interface SwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  label: string;
}

// Signal when on — a setting being active is a "live" thing in this system.
export function Switch({ checked, onChange, disabled, label }: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`shrink-0 flex h-8 w-[3.25rem] items-center rounded-full p-1 transition-colors duration-200 disabled:opacity-40 disabled:cursor-not-allowed ${
        checked ? "bg-signal" : "bg-ink/15"
      }`}
    >
      <span
        className={`h-6 w-6 rounded-full bg-white shadow-[0_1px_3px_rgba(0,0,0,0.25)] transition-transform duration-200 ease-[var(--ease-spring)] ${
          checked ? "translate-x-5 rtl:-translate-x-5" : "translate-x-0"
        }`}
      />
    </button>
  );
}
