import { useState } from "react";
import { PaymentElement, useElements, useStripe } from "@stripe/react-stripe-js";
import { ApiError } from "../lib/api";
import { Button } from "./ui";

export function PaymentStep({ onSucceeded }: { onSucceeded: (paymentIntentId: string) => Promise<void> }) {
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
    if (!paymentIntent || paymentIntent.status !== "succeeded") {
      setError(`Payment status: ${paymentIntent?.status ?? "unknown"}. Try again.`);
      setSubmitting(false);
      return;
    }

    try {
      await onSucceeded(paymentIntent.id);
      // no need to clear `submitting` — caller navigates away on success
    } catch (err) {
      // Stripe already confirmed the charge above by this point — a
      // failure here is placeOrder() rejecting the order itself (e.g. a
      // validation error), never the card/payment. A real bug caught live:
      // a custom-pinned location could fail order placement post-payment,
      // and showing the raw API error in isolation read as if the card had
      // been declined — always frame this as "payment succeeded, order
      // placement didn't" so it's never mistaken for a decline.
      const detail = err instanceof ApiError ? err.detail : "please contact support";
      setError(`Your payment went through, but we couldn't place the order (${detail}). You won't be charged again — try again or contact support.`);
      setSubmitting(false);
    }
  };

  return (
    <div>
      <PaymentElement />
      {error && <p className="text-sm text-diversity-red mt-3">{error}</p>}
      <div className="mt-4">
        <Button variant="primary" fullWidth onClick={handleSubmit} disabled={!stripe || submitting}>
          {submitting ? "Placing order…" : "Pay fee & place order"}
        </Button>
      </div>
    </div>
  );
}
