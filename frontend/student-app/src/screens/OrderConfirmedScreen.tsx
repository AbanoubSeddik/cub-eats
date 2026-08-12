import { useEffect } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";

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
    const timer = setTimeout(() => navigate(`/orders/${id}`, { replace: true }), AUTO_ADVANCE_MS);
    return () => clearTimeout(timer);
  }, [state, id, navigate]);

  if (!state) return null;

  return (
    <button
      onClick={() => navigate(`/orders/${id}`, { replace: true })}
      className="w-full flex flex-col items-center justify-center text-center px-page py-20 min-h-[60vh] animate-[route-banner-in_320ms_ease-out]"
    >
      <p className="text-label text-navy/40 mb-2">Order placed</p>
      <p className="text-display text-navy mb-3">#{state.orderNumber}</p>
      <p className="text-body text-navy/60">Sent to {state.restaurantName}</p>
    </button>
  );
}
