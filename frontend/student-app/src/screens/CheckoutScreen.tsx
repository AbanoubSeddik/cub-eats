import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { loadStripe, type Stripe } from "@stripe/stripe-js";
import { Elements } from "@stripe/react-stripe-js";
import { useCart } from "../context/CartContext";
import { useDeliveryLocation } from "../context/LocationContext";
import { useAuth } from "../context/AuthContext";
import { api, ApiError } from "../lib/api";
import { formatCents } from "../lib/money";
import type { PaymentMethod } from "../lib/types";
import { PaymentStep } from "../components/PaymentStep";
import { StepProgress } from "../components/StepProgress";
import { DropOffPicker } from "../components/DropOffPicker";
import { Button, Card, Sheet } from "../components/ui";
import { useTheme } from "../context/ThemeContext";

const STEP_LABELS = ["Confirm drop-off", "Payment method", "Service fee"];

export function CheckoutScreen() {
  const cart = useCart();
  const { theme } = useTheme();
  const { selected } = useDeliveryLocation();
  const { auth } = useAuth();
  const navigate = useNavigate();

  const [step, setStep] = useState(0);
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethod>("cash");
  const [pickerOpen, setPickerOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [checkout, setCheckout] = useState<{ clientSecret: string; stripePromise: Promise<Stripe | null> } | null>(null);

  const cartEmpty = cart.lines.length === 0 || !cart.restaurant;

  // Auth now happens at the cart screen, not here — a direct/deep link to
  // /checkout while unauthenticated just bounces back to where the OTP
  // prompt actually lives, same pattern as the existing cartEmpty/selected
  // guards below.
  useEffect(() => {
    if (cartEmpty) navigate("/restaurants", { replace: true });
    else if (!selected) navigate("/", { replace: true });
    else if (!auth) navigate("/cart", { replace: true });
  }, [cartEmpty, selected, auth, navigate]);

  // Step 3 (index 2) starts the Stripe PaymentIntent as soon as it's
  // reached, instead of behind its own extra "continue to payment" tap —
  // arriving at the step IS the action now.
  useEffect(() => {
    // Guard only checks `checkout`, not `loading`: under StrictMode's dev
    // double-invoke, the first effect instance's cleanup fires almost
    // immediately (well before its request resolves) and sets that
    // instance's own `cancelled` flag — if the guard here also checked
    // `loading`, the second (real, surviving) instance would see it
    // already true from the first's now-abandoned setLoading(true) and
    // never fire its own request, permanently wedging the screen on
    // "Starting payment…" with no request left to resolve it.
    if (step !== 2 || checkout) return;
    let cancelled = false;
    setError(null);
    setLoading(true);
    api
      .createPaymentIntent()
      .then((intent) => {
        if (cancelled) return;
        setCheckout({ clientSecret: intent.client_secret, stripePromise: loadStripe(intent.publishable_key) });
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof ApiError ? err.detail : "Couldn't start payment. Try again.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [step, checkout]);

  if (cartEmpty || !selected || !auth) return null;

  const placeOrder = async (paymentIntentId: string) => {
    if (!cart.restaurant) return;
    const restaurantName = cart.restaurant.name;
    const order = await api.placeOrder(auth.token, {
      restaurant_id: cart.restaurant.id,
      drop_point_id: selected.dropPoint.id,
      payment_method: paymentMethod,
      payment_intent_id: paymentIntentId,
      items: cart.lines.map((line) => ({ menu_item_id: line.menuItem.id, quantity: line.quantity })),
    });
    cart.clear();
    navigate(`/orders/${order.id}/confirmed`, {
      replace: true,
      state: { restaurantName, orderNumber: order.order_number },
    });
  };

  const dropOffLabel = selected.dropPoint.block_label
    ? `${selected.college.name} — Block ${selected.dropPoint.block_label}`
    : selected.college.name;

  return (
    <div className="px-page py-page pb-8">
      <h1 className="text-title text-navy mb-3">Checkout</h1>

      <div className="mb-5">
        <StepProgress currentStep={step} totalSteps={3} />
        <p className="text-label text-navy/40 mt-1.5">
          Step {step + 1} of 3 — {STEP_LABELS[step]}
        </p>
      </div>

      {/* Horizontal slide between steps: all 3 panels sit side by side in
          a nowrap flex row (each panel is the full width of this
          overflow-hidden viewport), and the row translates by one panel-
          width per step. */}
      <div className="overflow-hidden">
        <div className="flex transition-transform duration-[280ms] ease-out" style={{ transform: `translateX(-${step * 100}%)` }}>
          <div className="w-full shrink-0 pr-px">
            <Card className="mb-sm">
              <h2 className="text-label text-navy/50 mb-2">Order</h2>
              <ul className="text-sm text-navy/80 space-y-1 mb-2">
                {cart.lines.map((line) => (
                  <li key={line.menuItem.id} className="flex justify-between">
                    <span>
                      {line.quantity}&times; {line.menuItem.name}
                    </span>
                    <span>&euro;{(parseFloat(line.menuItem.price) * line.quantity).toFixed(2)}</span>
                  </li>
                ))}
              </ul>
              <div className="flex justify-between text-sm font-medium text-navy border-t border-navy/10 pt-2">
                <span>Food subtotal (pay on delivery)</span>
                <span className="text-price">&euro;{formatCents(cart.totalCents)}</span>
              </div>
            </Card>

            <Card className="mb-md">
              <h2 className="text-label text-navy/50 mb-2">Deliver to</h2>
              <button
                onClick={() => setPickerOpen(true)}
                className="w-full flex items-center gap-2 rounded-full border border-navy/20 pl-1.5 pr-4 py-1.5 hover:bg-navy/5 transition-colors duration-150"
              >
                <span className="h-6 w-6 rounded-full shrink-0" style={{ backgroundColor: selected.college.primary_color }} />
                <span className="text-sm font-medium text-navy flex-1 text-left">{dropOffLabel}</span>
                <span className="text-sm text-mobility-blue font-medium">Change</span>
              </button>
            </Card>

            <Button variant="primary" fullWidth onClick={() => setStep(1)}>
              Continue
            </Button>
          </div>

          <div className="w-full shrink-0 px-px">
            <Card className="mb-md">
              <h2 className="text-label text-navy/50 mb-2">Pay the restaurant/driver with</h2>
              <div className="flex gap-2">
                {(["cash", "card"] as PaymentMethod[]).map((method) => (
                  <button
                    key={method}
                    onClick={() => setPaymentMethod(method)}
                    className={`flex-1 py-2 rounded-full text-sm font-medium border capitalize transition-colors duration-150 ${
                      paymentMethod === method ? "bg-navy-solid text-white border-transparent" : "text-navy/70 border-navy/20"
                    }`}
                  >
                    {method}
                  </button>
                ))}
              </div>
            </Card>

            <div className="flex gap-2">
              <Button variant="secondary" fullWidth onClick={() => setStep(0)}>
                Back
              </Button>
              <Button variant="primary" fullWidth onClick={() => setStep(2)}>
                Continue
              </Button>
            </div>
          </div>

          <div className="w-full shrink-0 pl-px">
            <Card className="mb-md">
              <h2 className="text-label text-navy/50 mb-3">Service fee (platform only — food isn't charged here)</h2>
              {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}
              {loading && !checkout && <p className="text-sm text-navy/40 py-4 text-center">Starting payment…</p>}
              {checkout && (
                // Stripe Elements ships its own default (light) appearance —
                // without this, the card/wallet inputs would render as a
                // plain white box regardless of app theme. "night" is
                // Stripe's own dark preset, not a hand-tuned one.
                <Elements
                  key={theme}
                  stripe={checkout.stripePromise}
                  options={{ clientSecret: checkout.clientSecret, appearance: { theme: theme === "dark" ? "night" : "stripe" } }}
                >
                  <PaymentStep onSucceeded={placeOrder} />
                </Elements>
              )}
            </Card>

            <Button variant="secondary" fullWidth onClick={() => setStep(1)}>
              Back
            </Button>
          </div>
        </div>
      </div>

      <Sheet open={pickerOpen} onClose={() => setPickerOpen(false)} title="Change drop-off">
        <DropOffPicker onSelected={() => setPickerOpen(false)} />
      </Sheet>
    </div>
  );
}
