import { useNavigate } from "react-router-dom";
import { useCart } from "../context/CartContext";
import { formatCents } from "../lib/money";
import { Button, Card } from "../components/ui";

export function CartScreen() {
  const cart = useCart();
  const navigate = useNavigate();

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

      {/* Anchored full-width bar, not a floating Card — shadow points up
          instead of using Card's all-around elevation, since it's attached
          to the viewport edge, not sitting in open space. */}
      <div className="fixed bottom-0 left-0 right-0 bg-white px-page py-4 shadow-[0_-4px_16px_rgba(0,32,77,0.08)]">
        <div className="mx-auto max-w-2xl">
          <div className="flex justify-between text-sm text-navy/60 mb-3">
            <span>Subtotal (food, paid on delivery)</span>
            <span className="text-price text-navy">&euro;{formatCents(cart.totalCents)}</span>
          </div>
          <Button variant="primary" fullWidth onClick={() => navigate("/checkout")}>
            Checkout
          </Button>
        </div>
      </div>
    </div>
  );
}
