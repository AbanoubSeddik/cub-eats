import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { loadStripe, type Stripe } from "@stripe/stripe-js";
import { Elements } from "@stripe/react-stripe-js";
import { useCart } from "../context/CartContext";
import { useDeliveryLocation } from "../context/LocationContext";
import { api, ApiError } from "../lib/api";
import { formatCents } from "../lib/money";
import type { PaymentMethod } from "../lib/types";
import { PaymentStep } from "../components/PaymentStep";

export function CheckoutScreen() {
  const cart = useCart();
  const { selected } = useDeliveryLocation();
  const navigate = useNavigate();

  const [phone, setPhone] = useState("");
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethod>("cash");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [checkout, setCheckout] = useState<{ clientSecret: string; stripePromise: Promise<Stripe | null> } | null>(null);

  const cartEmpty = cart.lines.length === 0 || !cart.restaurant;

  useEffect(() => {
    if (cartEmpty) navigate("/restaurants", { replace: true });
    else if (!selected) navigate("/", { replace: true });
  }, [cartEmpty, selected, navigate]);

  if (cartEmpty || !selected) return null;

  const phoneValid = /^\+\d{8,15}$/.test(phone.trim());

  const startPayment = async () => {
    setError(null);
    if (!phoneValid) {
      setError("Enter your phone number in international format, e.g. +4915123456789");
      return;
    }
    setLoading(true);
    try {
      const intent = await api.createPaymentIntent();
      setCheckout({
        clientSecret: intent.client_secret,
        stripePromise: loadStripe(intent.publishable_key),
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't start payment. Try again.");
    } finally {
      setLoading(false);
    }
  };

  const placeOrder = async (paymentIntentId: string) => {
    if (!cart.restaurant) return;
    const order = await api.placeOrder({
      student_phone_number: phone.trim(),
      restaurant_id: cart.restaurant.id,
      drop_point_id: selected.dropPoint.id,
      payment_method: paymentMethod,
      payment_intent_id: paymentIntentId,
      items: cart.lines.map((line) => ({ menu_item_id: line.menuItem.id, quantity: line.quantity })),
    });
    cart.clear();
    navigate(`/orders/${order.id}`, { replace: true });
  };

  return (
    <div className="px-4 py-4 pb-8">
      <h1 className="text-xl font-bold text-neutral-900 mb-4">Checkout</h1>

      <section className="rounded-xl border border-neutral-200 bg-white p-4 mb-3">
        <h2 className="text-sm font-semibold text-neutral-500 mb-2">Order</h2>
        <ul className="text-sm text-neutral-700 space-y-1 mb-2">
          {cart.lines.map((line) => (
            <li key={line.menuItem.id} className="flex justify-between">
              <span>
                {line.quantity}&times; {line.menuItem.name}
              </span>
              <span>&euro;{(parseFloat(line.menuItem.price) * line.quantity).toFixed(2)}</span>
            </li>
          ))}
        </ul>
        <div className="flex justify-between text-sm font-medium text-neutral-900 border-t border-neutral-100 pt-2">
          <span>Food subtotal (pay {paymentMethod} on delivery)</span>
          <span>&euro;{formatCents(cart.totalCents)}</span>
        </div>
      </section>

      <section className="rounded-xl border border-neutral-200 bg-white p-4 mb-3">
        <h2 className="text-sm font-semibold text-neutral-500 mb-2">Deliver to</h2>
        <p className="text-sm text-neutral-800">
          {selected.college.name}
          {selected.dropPoint.block_label ? ` — Block ${selected.dropPoint.block_label}` : ""}
        </p>
      </section>

      {!checkout && (
        <>
          <section className="rounded-xl border border-neutral-200 bg-white p-4 mb-3">
            <h2 className="text-sm font-semibold text-neutral-500 mb-2">Your phone number</h2>
            <input
              type="tel"
              inputMode="tel"
              placeholder="+4915123456789"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              className="w-full rounded-lg border border-neutral-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
            />
            <p className="text-xs text-neutral-400 mt-1">Used so the restaurant/driver can reach you.</p>
          </section>

          <section className="rounded-xl border border-neutral-200 bg-white p-4 mb-4">
            <h2 className="text-sm font-semibold text-neutral-500 mb-2">Pay the restaurant/driver with</h2>
            <div className="flex gap-2">
              {(["cash", "card"] as PaymentMethod[]).map((method) => (
                <button
                  key={method}
                  onClick={() => setPaymentMethod(method)}
                  className={`flex-1 py-2 rounded-full text-sm font-medium border capitalize ${
                    paymentMethod === method ? "bg-brand text-white border-transparent" : "text-neutral-700 border-neutral-300"
                  }`}
                >
                  {method}
                </button>
              ))}
            </div>
          </section>

          {error && <p className="text-sm text-red-600 mb-3">{error}</p>}

          <button
            onClick={startPayment}
            disabled={loading}
            className="w-full py-3.5 rounded-full bg-brand text-white font-semibold disabled:opacity-60"
          >
            {loading ? "Starting payment…" : "Continue to service fee payment"}
          </button>
        </>
      )}

      {checkout && (
        <section className="rounded-xl border border-neutral-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-neutral-500 mb-3">Service fee (platform only — food isn't charged here)</h2>
          <Elements stripe={checkout.stripePromise} options={{ clientSecret: checkout.clientSecret }}>
            <PaymentStep onSucceeded={placeOrder} />
          </Elements>
        </section>
      )}
    </div>
  );
}
