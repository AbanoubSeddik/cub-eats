import { useState } from "react";
import { PaymentElement, useElements, useStripe } from "@stripe/react-stripe-js";
import { ApiError } from "../lib/api";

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
      setError(err instanceof ApiError ? err.detail : "Payment succeeded but placing the order failed. Contact support.");
      setSubmitting(false);
    }
  };

  return (
    <div>
      <PaymentElement />
      {error && <p className="text-sm text-red-600 mt-3">{error}</p>}
      <button
        onClick={handleSubmit}
        disabled={!stripe || submitting}
        className="w-full mt-4 py-3.5 rounded-full bg-brand text-white font-semibold disabled:opacity-60"
      >
        {submitting ? "Placing order…" : "Pay fee & place order"}
      </button>
    </div>
  );
}
