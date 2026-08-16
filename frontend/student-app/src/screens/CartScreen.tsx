import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useCart } from "../context/CartContext";
import { useAuth } from "../context/AuthContext";
import { api } from "../lib/api";
import { formatCents } from "../lib/money";
import { Button, Card } from "../components/ui";
import { OtpLogin } from "../components/OtpLogin";

export function CartScreen() {
  const cart = useCart();
  const { auth, logout } = useAuth();
  const navigate = useNavigate();
  const [feeCents, setFeeCents] = useState<number | null>(null);

  useEffect(() => {
    api.getPaymentConfig().then((config) => setFeeCents(config.amount)).catch(() => {});
  }, []);

  if (cart.lines.length === 0) {
    return (
      <div className="px-page py-16 text-center">
        <p className="text-navy/60 mb-4">Your cart is empty.</p>
        <Button variant="primary" onClick={() => navigate("/restaurants")}>
          Browse restaurants
        </Button>
      </div>
    );
  }

  return (
    <div className="px-page py-page pb-32">
      <h1 className="text-title text-navy mb-1">Your cart</h1>
      <p className="text-sm text-navy/60 mb-4">{cart.restaurant?.name}</p>

      <div className="space-y-sm">
        {cart.lines.map((line) => (
          <Card key={line.menuItem.id} className="flex items-center justify-between">
            <div>
              <p className="text-base font-medium text-navy">{line.menuItem.name}</p>
              <p className="text-price text-navy/70">&euro;{line.menuItem.price}</p>
            </div>
            <div className="flex items-center gap-3">
              <button
                onClick={() => cart.updateQuantity(line.menuItem.id, line.quantity - 1)}
                className="h-8 w-8 rounded-full border border-navy/20 text-navy flex items-center justify-center hover:bg-navy/5"
                aria-label="Decrease quantity"
              >
                −
              </button>
              <span className="w-4 text-center font-medium text-navy">{line.quantity}</span>
              <button
                onClick={() => cart.updateQuantity(line.menuItem.id, line.quantity + 1)}
                className="h-8 w-8 rounded-full border border-navy/20 text-navy flex items-center justify-center hover:bg-navy/5"
                aria-label="Increase quantity"
              >
                +
              </button>
            </div>
          </Card>
        ))}
      </div>

      {/* Auth lives here now, not inside checkout — this is the first
          moment there's a real commitment signal (a non-empty cart), so
          it's a natural ask rather than a wall before browsing. */}
      {!auth && (
        <div className="mt-sm">
          <OtpLogin />
        </div>
      )}

      {/* Anchored full-width bar, not a floating Card — shadow points up
          instead of using Card's all-around elevation, since it's attached
          to the viewport edge, not sitting in open space. */}
      <div className="fixed bottom-0 left-0 right-0 bg-surface px-page py-4 shadow-[0_-4px_16px_rgba(0,32,77,0.08)] dark:shadow-[0_-4px_16px_rgba(0,0,0,0.5)]">
        <div className="mx-auto max-w-2xl">
          <div className="flex justify-between text-sm text-navy/60 mb-1">
            <span>Subtotal (food, paid on delivery)</span>
            <span className="text-price text-navy">&euro;{formatCents(cart.totalCents)}</span>
          </div>
          <div className="flex justify-between text-sm text-navy/60 mb-3">
            <span>Service fee (paid now)</span>
            <span className="text-price text-navy">{feeCents !== null ? `€${formatCents(feeCents)}` : "…"}</span>
          </div>

          {auth && (
            <>
              <div className="flex items-center justify-between text-xs text-navy/40 mb-2">
                <span>Logged in as {auth.phoneNumber}</span>
                <button onClick={logout} className="text-navy/60 font-medium">
                  Log out
                </button>
              </div>
              <Button variant="primary" fullWidth onClick={() => navigate("/checkout")}>
                Checkout
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
