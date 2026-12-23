import { useEffect, useState } from "react";
import { Button } from "./ui";

// Inline fallback for the checkout payment step's own error boundary: a
// Stripe Element crash (or Stripe.js failing to load) replaces just the
// payment form, never the checkout screen or the cart.
export function PaymentFormFallback({ onRetry, onPayOnDelivery }: { onRetry: () => void; onPayOnDelivery?: () => void }) {
  return (
    <div className="text-center py-2" role="alert">
      <p className="text-body text-navy mb-1">Payment form failed to load</p>
      <p className="text-sm text-navy/60 mb-4">
        {onPayOnDelivery
          ? "Try again, or pay on delivery instead. Nothing has been charged."
          : "Check your connection and try again. Nothing has been charged."}
      </p>
      <div className="flex flex-col gap-2">
        <Button variant="primary" fullWidth onClick={onRetry}>
          Try again
        </Button>
        {onPayOnDelivery && (
          <Button variant="secondary" fullWidth onClick={onPayOnDelivery}>
            Pay on delivery instead
          </Button>
        )}
      </div>
    </div>
  );
}

// Stripe.js failing to load (flaky dorm wifi, an ad blocker) rejects the
// loadStripe() promise, which react-stripe-js never surfaces — the form
// would just stay blank. Re-throw it during render so the payment boundary
// catches it like any other Element crash.
export function StripeLoadGuard({ stripePromise }: { stripePromise: Promise<unknown> }) {
  const [failure, setFailure] = useState<{ error: unknown } | null>(null);
  useEffect(() => {
    let active = true;
    stripePromise.catch((error: unknown) => {
      if (active) setFailure({ error: error ?? new Error("Stripe.js failed to load") });
    });
    return () => {
      active = false;
    };
  }, [stripePromise]);
  if (failure) throw failure.error;
  return null;
}
