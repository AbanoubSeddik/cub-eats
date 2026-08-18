import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useCart } from "../context/CartContext";
import { useAuth } from "../context/AuthContext";
import { useDeliveryLocation } from "../context/LocationContext";
import { api } from "../lib/api";
import { formatCents } from "../lib/money";
import { Button, Card } from "../components/ui";
import { SwipeableRow } from "../components/SwipeableRow";

export function CartScreen() {
  const cart = useCart();
  // Auth is guaranteed here — RequireAuth gates the whole app now, login
  // happens before this screen is ever reachable. Still read from context
  // for the "Logged in as X / Log out" line and the token checkout needs.
  const { auth, logout } = useAuth();
  const { selected } = useDeliveryLocation();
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
          <SwipeableRow
            key={line.menuItem.id}
            direction="left"
            actionColor="var(--color-diversity-red)"
            actionLabel="Remove"
            onTrigger={() => cart.updateQuantity(line.menuItem.id, 0)}
          >
            <Card className="flex items-center justify-between">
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
          </SwipeableRow>
        ))}
      </div>

      {/* Anchored full-width bar, not a floating Card — shadow points up
          instead of using Card's all-around elevation, since it's attached
          to the viewport edge, not sitting in open space. Bottom padding
          uses max() so it keeps its normal 1rem in a browser tab but grows
          to clear the home indicator inset in the native shell. */}
      <div className="fixed bottom-0 left-0 right-0 bg-surface px-page pt-4 pb-[max(1rem,env(safe-area-inset-bottom))] shadow-[0_-4px_16px_rgba(0,32,77,0.08)] dark:shadow-[0_-4px_16px_rgba(0,0,0,0.5)]">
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
            <div className="flex items-center justify-between text-xs text-navy/40 mb-2">
              <span>Logged in as {auth.phoneNumber}</span>
              <button onClick={logout} className="text-navy/60 font-medium">
                Log out
              </button>
            </div>
          )}
          {/* Drop-off is a dedicated step now, reached from here when
              nothing's chosen yet — a returning student with a
              already-remembered drop-off (LocationContext persists it)
              skips straight to checkout instead of being asked again. */}
          <Button variant="primary" fullWidth onClick={() => navigate(selected ? "/checkout" : "/drop-off")}>
            {selected ? "Checkout" : "Choose drop-off"}
          </Button>
        </div>
      </div>
    </div>
  );
}
