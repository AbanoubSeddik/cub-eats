import { useNavigate } from "react-router-dom";
import { useCart } from "../context/CartContext";
import { formatCents } from "../lib/money";

export function CartScreen() {
  const cart = useCart();
  const navigate = useNavigate();

  if (cart.lines.length === 0) {
    return (
      <div className="px-4 py-16 text-center">
        <p className="text-neutral-500 mb-4">Your cart is empty.</p>
        <button onClick={() => navigate("/restaurants")} className="text-brand font-semibold">
          Browse restaurants
        </button>
      </div>
    );
  }

  return (
    <div className="px-4 py-4 pb-32">
      <h1 className="text-xl font-bold text-neutral-900 mb-1">Your cart</h1>
      <p className="text-sm text-neutral-500 mb-4">{cart.restaurant?.name}</p>

      <div className="space-y-3">
        {cart.lines.map((line) => (
          <div key={line.menuItem.id} className="flex items-center justify-between rounded-xl border border-neutral-200 bg-white px-4 py-3">
            <div>
              <p className="font-medium text-neutral-900">{line.menuItem.name}</p>
              <p className="text-sm text-neutral-500">&euro;{line.menuItem.price}</p>
            </div>
            <div className="flex items-center gap-3">
              <button
                onClick={() => cart.updateQuantity(line.menuItem.id, line.quantity - 1)}
                className="h-8 w-8 rounded-full border border-neutral-300 text-neutral-600 flex items-center justify-center hover:bg-neutral-100"
                aria-label="Decrease quantity"
              >
                −
              </button>
              <span className="w-4 text-center font-medium">{line.quantity}</span>
              <button
                onClick={() => cart.updateQuantity(line.menuItem.id, line.quantity + 1)}
                className="h-8 w-8 rounded-full border border-neutral-300 text-neutral-600 flex items-center justify-center hover:bg-neutral-100"
                aria-label="Increase quantity"
              >
                +
              </button>
            </div>
          </div>
        ))}
      </div>

      <div className="fixed bottom-0 left-0 right-0 bg-white border-t border-neutral-200 px-4 py-4">
        <div className="mx-auto max-w-2xl">
          <div className="flex justify-between text-sm text-neutral-600 mb-3">
            <span>Subtotal (food, paid on delivery)</span>
            <span>&euro;{formatCents(cart.totalCents)}</span>
          </div>
          <button
            onClick={() => navigate("/checkout")}
            className="w-full py-3.5 rounded-full bg-brand text-white font-semibold"
          >
            Checkout
          </button>
        </div>
      </div>
    </div>
  );
}
