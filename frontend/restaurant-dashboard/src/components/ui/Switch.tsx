interface SwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  label: string;
}

// Same track/thumb sizing and healthy-green/navy-20 colors as the
// pre-existing open/closed toggle (QueueScreen, now moved to ManageScreen)
// — extracted into a reusable primitive rather than reinvented, so a menu
// item's availability toggle reads as the same kind of control. Green for
// "on" here too: per-item availability is a routine flip like open/closed,
// not a destructive action (Diversity Red stays reserved for Refuse).
export function Switch({ checked, onChange, disabled, label }: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`shrink-0 flex h-6 w-11 items-center rounded-full p-0.5 transition-colors duration-150 disabled:opacity-50 ${
        checked ? "bg-healthy-green" : "bg-navy/20"
      }`}
    >
      {/* rtl:-translate-x-5 alongside the base translate-x-5 — a hard-coded
          transform is the one thing here that doesn't auto-mirror under
          dir="rtl" on its own (unlike the flex layout around it). */}
      <span
        className={`h-5 w-5 rounded-full bg-white shadow transition-transform duration-150 ${checked ? "translate-x-5 rtl:-translate-x-5" : "translate-x-0"}`}
      />
    </button>
  );
}
