// Shared by DealForm/BundleForm (starts_at/ends_at <-> the <input
// type="datetime-local"> string) and DealRow/BundleRow (the "Starts.../
// Active until.../Ended" status label) — Deal and Bundle share the exact
// same starts_at/ends_at shape (see the backend's models.Bundle docstring:
// Bundle mirrors Deal's field pattern, just optional as a pair), so the
// conversion/label logic is genuinely shared, not just copy-pasted twice.

// datetime-local has no timezone of its own — the browser treats the
// value as local time, so new Date(value)/.toISOString() round-trips
// correctly through UTC without any manual offset math.
export function toDatetimeLocal(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

const dateFormatter = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

export interface ScheduleStatus {
  label: string;
  className: string;
}

type TFunc = (key: string, opts?: Record<string, unknown>) => string;

// `t` passed in rather than called via a hook — this stays a plain
// function, not a component, so it can't call useTranslation() itself.
// Reuses the existing dealRow.* translation keys for both Deal and Bundle
// status labels — the wording ("Starts {{date}}" / "Ended" / "Active
// until {{date}}") is already generic, not deal-specific, so this avoids
// duplicating the same three strings under a new namespace across all 4
// locale files.
//
// null return means "no window set, nothing to show" — Deal never hits
// this (starts_at/ends_at are always required there), but most Bundles
// will.
export function scheduleStatus(startsAt: string | null, endsAt: string | null, t: TFunc): ScheduleStatus | null {
  if (!startsAt || !endsAt) return null;
  const now = new Date();
  const starts = new Date(startsAt);
  const ends = new Date(endsAt);
  if (now < starts) return { label: t("dealRow.startsAt", { date: dateFormatter.format(starts) }), className: "text-navy/50" };
  if (now > ends) return { label: t("dealRow.ended"), className: "text-navy/30" };
  return { label: t("dealRow.activeUntil", { date: dateFormatter.format(ends) }), className: "text-healthy-green font-medium" };
}
