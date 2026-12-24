import { useEffect, useState } from "react";
import { Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import type { RestaurantBySlug } from "../lib/types";
import { RestaurantAvatar } from "../components/RestaurantAvatar";
import { Button, Card } from "../components/ui";

// sessionStorage key for where this visit came from (e.g. ref=wa — the
// restaurant's WhatsApp-group share link). Read at checkout
// (orderSourceFor) and sent as `source` with the order, stored on
// Order.source (shown/filterable in Django admin).
export const ORDER_SOURCE_STORAGE_KEY = "cubeats.orderSource";

/** The recorded ref, only if it was recorded for this same restaurant —
 * an order from a different restaurant than the shared link isn't
 * attributed to that link. Best-effort: unreadable storage → none. */
export function orderSourceFor(restaurantId: number): string | undefined {
  try {
    const raw = sessionStorage.getItem(ORDER_SOURCE_STORAGE_KEY);
    if (!raw) return undefined;
    const parsed = JSON.parse(raw) as { ref?: string; restaurant_id?: number };
    return parsed.restaurant_id === restaurantId && parsed.ref ? parsed.ref : undefined;
  } catch {
    return undefined;
  }
}

type State =
  | { kind: "loading" }
  | { kind: "found"; restaurant: RestaurantBySlug }
  | { kind: "not_found" }
  | { kind: "error"; message: string };

// /r/:slug — the "Order on CUB Eats" link a restaurant posts in its
// WhatsApp group. Sits under RequireAuth like every other screen, so a
// logged-out student is bounced through OTP login with this exact URL as
// `from` and lands right back here afterwards (LoginScreen already
// restores pathname + search), then straight onto the menu.
//
// An open restaurant redirects immediately — no interstitial, the link
// should feel like opening the menu directly. Only the two cases that need
// explaining get a screen: closed, and unknown slug. Both keep a way to
// browse the other restaurants so the link is never a dead end.
export function RestaurantLinkScreen() {
  const { slug = "" } = useParams();
  const [searchParams] = useSearchParams();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);
  const navigate = useNavigate();

  useEffect(() => {
    let cancelled = false;
    setState({ kind: "loading" });
    api
      .getRestaurantBySlug(slug)
      .then((restaurant) => {
        if (cancelled) return;
        const ref = searchParams.get("ref");
        if (ref) {
          try {
            sessionStorage.setItem(
              ORDER_SOURCE_STORAGE_KEY,
              JSON.stringify({ ref, slug: restaurant.slug, restaurant_id: restaurant.id, at: new Date().toISOString() }),
            );
          } catch {
            // storage unavailable (private mode) — attribution is best-effort
          }
        }
        setState({ kind: "found", restaurant });
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) setState({ kind: "not_found" });
        else setState({ kind: "error", message: err instanceof ApiError ? err.detail : "Check your connection and try again." });
      });
    return () => {
      cancelled = true;
    };
  }, [slug, searchParams, attempt]);

  if (state.kind === "loading") {
    return <p className="text-sm text-navy/40 py-10 text-center">Loading…</p>;
  }

  if (state.kind === "found" && state.restaurant.is_active) {
    return <Navigate to={`/restaurants/${state.restaurant.id}`} replace />;
  }

  return (
    <div className="px-page py-page">
      {state.kind === "found" && (
        <Card className="flex flex-col items-center text-center gap-3 py-8">
          <RestaurantAvatar name={state.restaurant.name} imageUrl={state.restaurant.image_url} size={72} />
          <div>
            <h1 className="text-title text-navy">{state.restaurant.name} is closed right now</h1>
            <p className="text-body text-navy/60 mt-1">
              You can still look at their menu — ordering opens again as soon as they're back.
            </p>
          </div>
          <div className="w-full flex flex-col gap-2 mt-2">
            <Button fullWidth onClick={() => navigate("/restaurants")}>Browse open restaurants</Button>
            <Button variant="secondary" fullWidth onClick={() => navigate(`/restaurants/${state.restaurant.id}`)}>
                See {state.restaurant.name}'s menu
              </Button>
          </div>
        </Card>
      )}

      {state.kind === "not_found" && (
        <Card className="flex flex-col items-center text-center gap-3 py-8">
          <h1 className="text-title text-navy">We couldn't find that restaurant</h1>
          <p className="text-body text-navy/60">
            The link might be mistyped or out of date. Every restaurant on CUB Eats is one tap away below.
          </p>
          <Button fullWidth onClick={() => navigate("/restaurants")}>Browse restaurants</Button>
        </Card>
      )}

      {state.kind === "error" && (
        <Card className="flex flex-col items-center text-center gap-3 py-8">
          <h1 className="text-title text-navy">Couldn't open this restaurant</h1>
          <p className="text-body text-navy/60">{state.message}</p>
          <div className="w-full flex flex-col gap-2 mt-2">
            <Button fullWidth onClick={() => setAttempt((n) => n + 1)}>
              Try again
            </Button>
            <Button variant="secondary" fullWidth onClick={() => navigate("/restaurants")}>
                Browse restaurants
              </Button>
          </div>
        </Card>
      )}
    </div>
  );
}
