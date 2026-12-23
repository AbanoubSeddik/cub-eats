import { isChunkLoadError } from "../lib/clientErrors";
import { Button, Card } from "./ui";

// Rendered by the top-level boundary in main.tsx — i.e. *outside* the
// router and every context provider, since any of them may be what broke.
// So navigation is a plain full-page load (window.location), which also
// discards whatever in-memory state caused the crash. The cart lives in
// localStorage and survives. Never shows the error itself to the user.
export function AppCrashFallback({ error, reset }: { error: unknown; reset: () => void }) {
  const path = window.location.pathname;
  const onOrderRoute = /^\/(checkout|orders\/|history)|^\/g\/[^/]+\/checkout/.test(path);
  const staleOrOffline = isChunkLoadError(error) || !navigator.onLine;
  const go = (to: string) => window.location.assign(to);

  return (
    <div className="min-h-dvh bg-light-grey px-page py-page flex items-center justify-center">
      <Card className="w-full max-w-[24rem] text-center">
        {staleOrOffline ? (
          <>
            <h1 className="text-title text-navy mb-2">{navigator.onLine ? "CUB Eats was updated" : "You're offline"}</h1>
            <p className="text-body text-navy/70 mb-5">
              {navigator.onLine
                ? "Part of the app couldn't load because a newer version is out. Reload to get it — your cart is kept."
                : "Part of the app couldn't load. Check your connection, then reload — your cart is kept."}
            </p>
            <div className="flex flex-col gap-2">
              <Button variant="primary" fullWidth onClick={() => window.location.reload()}>
                Reload
              </Button>
              <Button variant="secondary" fullWidth onClick={() => go("/restaurants")}>
                Go to restaurants
              </Button>
            </div>
          </>
        ) : (
          <>
            <h1 className="text-title text-navy mb-2">Sorry, something went wrong</h1>
            <p className="text-body text-navy/70 mb-5">
              This screen hit a problem on our side. Your cart is safe{onOrderRoute ? ", and any order you've placed is still going through" : ""}.
            </p>
            <div className="flex flex-col gap-2">
              <Button variant="primary" fullWidth onClick={reset}>
                Try again
              </Button>
              {onOrderRoute && (
                <Button variant="secondary" fullWidth onClick={() => go("/history")}>
                  View my orders
                </Button>
              )}
              <Button variant="secondary" fullWidth onClick={() => go("/restaurants")}>
                Go to restaurants
              </Button>
            </div>
          </>
        )}
      </Card>
    </div>
  );
}
