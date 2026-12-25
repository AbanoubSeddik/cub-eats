import { useEffect } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { haptic } from "../lib/haptics";

interface ConfirmedState {
  restaurantName: string;
  orderNumber: string;
}

const AUTO_ADVANCE_MS = 1500;

// A brief beat between "payment succeeded" and the tracking screen —
// placeOrder() used to navigate straight into tracking with no moment
// acknowledging the (first-time, real-money) payment just went through.
// Reached only via CheckoutScreen's navigate() call, which carries the
// order number/restaurant name as router state — a direct visit (reload,
// back button, shared link) has none of that, so this just steps through
// to tracking instead of showing a confirmation with nothing to confirm.
export function OrderConfirmedScreen() {
  const { id } = useParams<{ id: string }>();
  const location = useLocation();
  const navigate = useNavigate();
  const state = location.state as ConfirmedState | null;

  useEffect(() => {
    if (!state) {
      navigate(`/orders/${id}`, { replace: true });
      return;
    }
    haptic("success");
    const timer = setTimeout(() => navigate(`/orders/${id}`, { replace: true }), AUTO_ADVANCE_MS);
    return () => clearTimeout(timer);
  }, [state, id, navigate]);

  if (!state) return null;

  return (
    <button
      onClick={() => navigate(`/orders/${id}`, { replace: true })}
      className="w-full flex flex-col items-center justify-center text-center px-page py-16 min-h-[70vh]"
    >
      {/* The one earned celebration in the flow: the ticket is stamped. */}
      <span className="relative mb-6 rounded-card bg-ticket text-on-ticket px-8 pt-6 pb-7 shadow-lift animate-rise">
        <span className="block text-label text-on-ticket/60">Order placed</span>
        <span className="block text-display mt-1">#{state.orderNumber}</span>
        <span className="absolute -bottom-4 -end-4 rounded-tile bg-sticker text-on-sticker px-3 py-1.5 text-sm font-black uppercase tracking-[0.06em] shadow-card animate-stamp [animation-delay:180ms]">
          Sent!
        </span>
      </span>
      <span className="text-headline text-ink">Sent to {state.restaurantName}</span>
      <span className="mt-1 text-sm text-ink/55">Opening live tracking…</span>
    </button>
  );
}
