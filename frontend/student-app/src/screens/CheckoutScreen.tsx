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
import { OtpLogin } from "../components/OtpLogin";
import { Button, Card } from "../components/ui";

export function CheckoutScreen() {
  const cart = useCart();
  const { selected } = useDeliveryLocation();
  const { auth, logout } = useAuth();
  const navigate = useNavigate();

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

  const startPayment = async () => {
    setError(null);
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
    if (!cart.restaurant || !auth) return;
    const order = await api.placeOrder(auth.token, {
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
    <div className="px-page py-page pb-8">
      <h1 className="text-title text-navy mb-4">Checkout</h1>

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
          <span>Food subtotal (pay {paymentMethod} on delivery)</span>
          <span className="text-price">&euro;{formatCents(cart.totalCents)}</span>
        </div>
      </Card>

      <Card className="mb-sm">
        <h2 className="text-label text-navy/50 mb-2">Deliver to</h2>
        <p className="text-sm text-navy/80">
          {selected.college.name}
          {selected.dropPoint.block_label ? ` — Block ${selected.dropPoint.block_label}` : ""}
        </p>
      </Card>

      {!auth && (
        <div className="mb-sm">
          <OtpLogin />
        </div>
      )}

      {auth && !checkout && (
        <>
          <Card className="mb-sm">
            <h2 className="text-label text-navy/50 mb-2">Verified number</h2>
            <div className="flex items-center justify-between">
              <p className="text-sm text-navy/80">{auth.phoneNumber}</p>
              <button onClick={logout} className="text-sm text-navy font-medium">
                Not you?
              </button>
            </div>
          </Card>

          <Card className="mb-md">
            <h2 className="text-label text-navy/50 mb-2">Pay the restaurant/driver with</h2>
            <div className="flex gap-2">
              {(["cash", "card"] as PaymentMethod[]).map((method) => (
                <button
                  key={method}
                  onClick={() => setPaymentMethod(method)}
                  className={`flex-1 py-2 rounded-full text-sm font-medium border capitalize transition-colors duration-150 ${
                    paymentMethod === method ? "bg-navy text-white border-transparent" : "text-navy/70 border-navy/20"
                  }`}
                >
                  {method}
                </button>
              ))}
            </div>
          </Card>

          {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

          <Button variant="primary" fullWidth onClick={startPayment} disabled={loading}>
            {loading ? "Starting payment…" : "Continue to service fee payment"}
          </Button>
        </>
      )}

      {auth && checkout && (
        <Card>
          <h2 className="text-label text-navy/50 mb-3">Service fee (platform only — food isn't charged here)</h2>
          <Elements stripe={checkout.stripePromise} options={{ clientSecret: checkout.clientSecret }}>
            <PaymentStep onSucceeded={placeOrder} />
          </Elements>
        </Card>
      )}
    </div>
  );
}
