// Dev-only crash probe for exercising the error boundaries by hand:
//   /restaurants?devCrash=app      → top-level fallback
//   /checkout?devCrash=payment     → inline payment-form fallback
// It keeps throwing (React re-renders once more after a concurrent-render
// error, so a throw-once probe would just "recover" silently) until a
// boundary has committed its fallback, so the next re-mount recovers.
// Gated on import.meta.env.DEV, so production builds drop it entirely.
let disarmed = false;

export function disarmDevCrashes() {
  disarmed = true;
}

export function DevCrashProbe({ scope }: { scope: "app" | "payment" }) {
  if (import.meta.env.DEV && !disarmed && new URLSearchParams(window.location.search).get("devCrash") === scope) {
    throw new Error(`devCrash=${scope}: intentional test crash`);
  }
  return null;
}
