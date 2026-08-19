interface SwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  label: string;
}

// Navy-solid for "on" (not Mobility Blue — CLAUDE.md reserves Blue for the
// primary CTA per screen and things genuinely "in motion"; a settings
// toggle is neither. Same fixed solid-navy token already used for the
// checkout's selected payment-method chip, applied here to the same kind
// of "selected/active" state).
export function Switch({ checked, onChange, disabled, label }: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`shrink-0 flex h-7 w-12 items-center rounded-full p-0.5 transition-colors duration-150 disabled:opacity-40 disabled:cursor-not-allowed ${
        checked ? "bg-navy-solid" : "bg-navy/20"
      }`}
    >
      <span
        className={`h-6 w-6 rounded-full bg-white shadow transition-transform duration-150 ${checked ? "translate-x-5" : "translate-x-0"}`}
      />
    </button>
  );
}
