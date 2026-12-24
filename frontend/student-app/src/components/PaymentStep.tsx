import { useState } from "react";
import { PaymentElement, useElements, useStripe } from "@stripe/react-stripe-js";
import { ApiError, friendlyCheckoutError } from "../lib/api";
import { Button } from "./ui";

// Stripe.js confirms the PaymentIntent in place. Every intent is created
// with capture_method=manual, so a successful confirmation leaves it
// "requires_capture" — the card is *authorized* (held), not charged. The
// charge is captured only when the restaurant accepts; if it refuses or
// never responds, the hold is released and nothing is taken.
export function PaymentStep({
  onAuthorized,
  onPlacementFailed,
  submitLabel,
}: {
  onAuthorized: (paymentIntentId: string) => Promise<void>;
  // The intent is released server-side when placement fails, so the
  // parent must start a fresh one; it also owns showing the message
  // (this component is re-mounted for the new intent).
  onPlacementFailed: (message: string) => void;
  submitLabel: string;
}) {
  const stripe = useStripe();
  const elements = useElements();
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async () => {
    if (!stripe || !elements) return;
    setSubmitting(true);
    setError(null);

    const { error: confirmError, paymentIntent } = await stripe.confirmPayment({
      elements,
      redirect: "if_required",
    });

    if (confirmError) {
      setError(confirmError.message ?? "Payment failed. Check your card details and try again.");
      setSubmitting(false);
      return;
    }
    if (!paymentIntent || (paymentIntent.status !== "requires_capture" && paymentIntent.status !== "succeeded")) {
      setError(`Payment status: ${paymentIntent?.status ?? "unknown"}. Try again.`);
      setSubmitting(false);
      return;
    }

    try {
      await onAuthorized(paymentIntent.id);
      // no need to clear `submitting` — caller navigates away on success
    } catch (err) {
      // The card was only authorized above — a failure here is order
      // placement rejecting the order (e.g. an item just sold out), never
      // a decline. The server releases the authorization on every such
      // failure, so say exactly that rather than anything that reads like
      // a declined card or a lost payment.
      if (err instanceof ApiError && err.status === 429) {
        onPlacementFailed(`${friendlyCheckoutError(err, "")} Nothing was charged — the hold on your card has been released.`);
        return;
      }
      const detail = err instanceof ApiError ? friendlyCheckoutError(err, "please try again") : "please try again";
      onPlacementFailed(`We couldn't place the order (${detail}). Nothing was charged — the hold on your card has been released.`);
    }
  };

  return (
    <div>
      <PaymentElement />
      {error && <p className="text-sm text-diversity-red mt-3">{error}</p>}
      <div className="mt-4">
        <Button variant="primary" fullWidth onClick={handleSubmit} disabled={!stripe || submitting}>
          {submitting ? "Placing order…" : submitLabel}
        </Button>
      </div>
    </div>
  );
}
