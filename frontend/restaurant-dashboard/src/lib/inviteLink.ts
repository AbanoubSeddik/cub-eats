// Restaurant invite links look like `<dashboard>/join#i=<token>` (fragment,
// so the token never reaches a server log or a Referer header). Same
// handling as the dashboard login link (lib/magicLink.ts): read once, scrub
// the address bar to plain `/join`, keep the token in memory only.

let pendingInvite: string | null = null;

/** Reads `#i=` (if present) into memory and rewrites the URL to `/join`.
 * Returns the invite held in memory (survives StrictMode's double render). */
export function captureInviteFromHash(): string | null {
  const invite = new URLSearchParams(window.location.hash.slice(1)).get("i");
  if (invite) {
    pendingInvite = invite;
    window.history.replaceState(null, "", "/join");
  }
  return pendingInvite;
}

export function forgetInvite(): void {
  pendingInvite = null;
}

// Which wizard step to resume at after a reload or the Stripe round trip
// (Stripe returns to /manage; the banner's "Continue setup" brings the
// restaurant back here). Not a secret — just a number.
const STEP_KEY = "cubeats-dashboard.onboardingStep";

export function storedStep(): number | null {
  const value = Number(localStorage.getItem(STEP_KEY));
  return Number.isInteger(value) && value >= 1 && value <= 6 ? value : null;
}

export function storeStep(step: number | null): void {
  if (step === null) localStorage.removeItem(STEP_KEY);
  else localStorage.setItem(STEP_KEY, String(step));
}
