import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { loadStripe, type Stripe } from "@stripe/stripe-js";
import { Elements } from "@stripe/react-stripe-js";
import { useCart, cartLineId } from "../context/CartContext";
import { locationColor, locationLabel, useDeliveryLocation } from "../context/LocationContext";
import { useAuth } from "../context/AuthContext";
import { api, ApiError } from "../lib/api";
import { computeDiscountCents, formatCents } from "../lib/money";
import type { PaymentMethod } from "../lib/types";
import { PaymentStep } from "../components/PaymentStep";
import { DeliveryTimePicker } from "../components/DeliveryTimePicker";
import { slotPayload, type SlotChoice } from "../lib/slotTime";
import { StepProgress } from "../components/StepProgress";
import { Button, Card } from "../components/ui";
import { useTheme } from "../context/ThemeContext";
import type { ActiveDeal, GroupState, PaymentConfigResponse } from "../lib/types";
import { groupDropOffLabel } from "./GroupScreen";

const STEP_LABELS = ["Payment method", "Service fee"];

/** One line of the read-only order summary — built from either the solo
 * cart or a locked group cart, so the rest of checkout (payment method,
 * service-fee payment) is literally the same code for both. */
interface SummaryLine {
  key: string;
  quantity: number;
  name: string;
  price: string;
  isBundle: boolean;
  constituents: string | null;
  notes: string;
  contributor: string | null;
}

export function CheckoutScreen() {
  const cart = useCart();
  // Group-order mode: /g/:code/checkout (host only, cart locked). Items,
  // restaurant and drop-off come from the group; payment is identical.
  const { code: groupCode } = useParams<{ code: string }>();
  const groupMode = !!groupCode;
  const [group, setGroup] = useState<GroupState | null>(null);
  const { theme } = useTheme();
  const { selected } = useDeliveryLocation();
  const { auth } = useAuth();
  const navigate = useNavigate();

  const [step, setStep] = useState(0);
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethod>("cash");
  // null = ASAP (default). See DeliveryTimePicker.
  const [slot, setSlot] = useState<SlotChoice>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [checkout, setCheckout] = useState<{ clientSecret: string; stripePromise: Promise<Stripe | null> } | null>(null);
  const [feeConfig, setFeeConfig] = useState<PaymentConfigResponse | null>(null);
  const [activeDeal, setActiveDeal] = useState<ActiveDeal | null>(null);
  // Set synchronously (not state) right before placeOrder() clears the cart
  // and navigates to the confirmation screen. Without this, clearing the
  // cart makes this component briefly see cartEmpty=true while it's still
  // mounted, and the guard effect below fires navigate("/restaurants"),
  // racing with (and sometimes winning over) the intended navigate to
  // /orders/:id/confirmed — a real bug caught live: order placement
  // silently landed back on the restaurant list instead of confirmation.
  const orderPlacedRef = useRef(false);

  const cartEmpty = cart.lines.length === 0 || !cart.restaurant;
  const restaurant = groupMode ? (group?.restaurant ?? null) : cart.restaurant;

  // Group mode: load the group; bounce back to its screen unless we're the
  // host of a locked cart (the server enforces this regardless).
  useEffect(() => {
    if (!groupMode || !auth || !groupCode) return;
    api
      .getGroup(auth.token, groupCode)
      .then((result) => {
        if (!result.is_member || !result.me?.is_host || result.status !== "locked") {
          navigate(`/g/${groupCode}`, { replace: true });
          return;
        }
        setGroup(result);
        if (result.delivery_slot_id && result.scheduled_for) {
          setSlot({ slot_id: result.delivery_slot_id, scheduled_for: result.scheduled_for, cutoff_at: "" });
        }
      })
      .catch(() => navigate(`/g/${groupCode}`, { replace: true }));
  }, [groupMode, groupCode, auth, navigate]);

  // Drop-off is now chosen at its own dedicated step before checkout (see
  // CLAUDE.md's Login -> Restaurant -> Drop off -> Checkout flow) — a
  // direct/deep link to /checkout with no drop-off chosen yet bounces there
  // instead of into an editable step within checkout itself.
  useEffect(() => {
    if (orderPlacedRef.current || groupMode) return;
    if (cartEmpty) navigate("/restaurants", { replace: true });
    else if (!selected) navigate("/drop-off", { replace: true });
  }, [cartEmpty, selected, navigate, groupMode]);

  useEffect(() => {
    if (!auth) return;
    api.getPaymentConfig(auth.token).then(setFeeConfig).catch(() => {});
  }, [auth]);

  // Food-price deal — separate from feeConfig above (that's the service
  // fee only). Mirrors CartScreen's same fetch, since a student can reach
  // Checkout directly from Cart without this component ever having seen
  // the deal before.
  const restaurantId = restaurant?.id;
  useEffect(() => {
    if (!restaurantId) {
      setActiveDeal(null);
      return;
    }
    api
      .getActiveDeal(restaurantId)
      .then((r) => setActiveDeal(r.active_deal))
      .catch(() => setActiveDeal(null));
  }, [restaurantId]);

  // Step 2 (index 1, the last step) starts the Stripe PaymentIntent as soon
  // as it's reached, instead of behind its own extra "continue to payment"
  // tap — arriving at the step IS the action now. Skipped entirely when a
  // referral credit covers the fee (Stripe can't create a zero-amount
  // PaymentIntent anyway) — that branch renders its own direct "Place
  // order" button instead, no payment step needed at all.
  useEffect(() => {
    // Guard only checks `checkout`, not `loading`: under StrictMode's dev
    // double-invoke, the first effect instance's cleanup fires almost
    // immediately (well before its request resolves) and sets that
    // instance's own `cancelled` flag — if the guard here also checked
    // `loading`, the second (real, surviving) instance would see it
    // already true from the first's now-abandoned setLoading(true) and
    // never fire its own request, permanently wedging the screen on
    // "Starting payment…" with no request left to resolve it.
    if (step !== 1 || checkout || !feeConfig || feeConfig.credit_available) return;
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
  }, [step, checkout, feeConfig]);

  // RequireAuth already guarantees `auth` is set for every route this
  // screen can be reached from — this is a type-narrowing check for
  // `auth.token` below, not a real redirect path.
  if (!auth) return null;
  if (groupMode ? !group : cartEmpty || !selected) return null;

  const summaryLines: SummaryLine[] = group
    ? group.lines.map((line) => ({
        key: `g${line.id}`,
        quantity: line.quantity,
        name: line.name,
        price: line.unit_price,
        isBundle: line.kind === "bundle",
        constituents: line.bundle_items.length ? line.bundle_items.map((i) => `${i.quantity}× ${i.name}`).join(", ") : null,
        notes: line.notes,
        contributor: group.members.find((m) => m.id === line.member_id)?.display_name ?? null,
      }))
    : cart.lines.map((line) => ({
        key: cartLineId(line),
        quantity: line.quantity,
        name: line.kind === "bundle" ? line.bundle.name : line.menuItem.name,
        price: line.kind === "bundle" ? line.bundle.price : line.menuItem.price,
        isBundle: line.kind === "bundle",
        constituents: line.kind === "bundle" ? line.bundle.items.map((i) => `${i.quantity}× ${i.name}`).join(", ") : null,
        notes: line.kind === "menu_item" ? line.notes : "",
        contributor: null,
      }));
  const totalCents = group ? Math.round(parseFloat(group.total) * 100) : cart.totalCents;

  const placeOrder = async (paymentIntentId?: string) => {
    if (group && groupCode) {
      const order = await api.checkoutGroup(auth.token, groupCode, {
        payment_method: paymentMethod,
        payment_intent_id: paymentIntentId,
        ...slotPayload(slot),
      });
      orderPlacedRef.current = true;
      navigate(`/orders/${order.id}/confirmed`, {
        replace: true,
        state: { restaurantName: group.restaurant.name, orderNumber: order.order_number },
      });
      return;
    }
    if (!cart.restaurant || !selected) return;
    const restaurantName = cart.restaurant.name;
    const order = await api.placeOrder(auth.token, {
      restaurant_id: cart.restaurant.id,
      ...(selected.kind === "custom"
        ? { custom_lat: selected.lat, custom_lng: selected.lng, custom_address: selected.address }
        : { drop_point_id: selected.dropPoint.id }),
      payment_method: paymentMethod,
      payment_intent_id: paymentIntentId,
      ...slotPayload(slot),
      items: cart.lines.map((line) =>
        line.kind === "bundle"
          ? { bundle_id: line.bundle.id, quantity: line.quantity }
          : { menu_item_id: line.menuItem.id, quantity: line.quantity, notes: line.notes },
      ),
    });
    orderPlacedRef.current = true;
    cart.clear();
    navigate(`/orders/${order.id}/confirmed`, {
      replace: true,
      state: { restaurantName, orderNumber: order.order_number },
    });
  };

  const placeOrderWithCredit = async () => {
    setError(null);
    setLoading(true);
    try {
      await placeOrder(undefined);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't place the order. Try again.");
      setLoading(false);
    }
  };

  const dropOffLabel = group ? groupDropOffLabel(group) : locationLabel(selected!);

  return (
    <div className="px-page py-page pb-8">
      <h1 className="text-title text-navy mb-3">{group ? "Group checkout" : "Checkout"}</h1>
      {group && (
        <p className="text-sm text-navy/60 -mt-2 mb-3">
          You pay the service fee and place one order for all {group.members.length}. Everyone pays their own food on delivery.
        </p>
      )}

      {/* Order + drop-off are context now, not steps — both were already
          decided (drop-off at its own dedicated screen, items back in the
          cart), so they're shown for confirmation only. "Change" on
          drop-off routes back to that dedicated screen instead of
          reopening an inline editor here. */}
      <Card className="mb-sm">
        <h2 className="text-label text-navy/50 mb-2">Order</h2>
        {/* Hairline dividers, not per-item cards — this is a condensed
            confirmation summary (the cart itself already showed each item
            as its own Card), so the shape-language goal CLAUDE.md calls out
            ("menu rows flatten to hairline dividers once a list is long, to
            avoid card fatigue") applies here, not there. */}
        <ul className="text-sm text-navy/80 mb-2 divide-y divide-navy/10">
          {summaryLines.map((line) => (
            <li key={line.key} className="py-1.5 first:pt-0 last:pb-0">
              <div className="flex justify-between">
                <span>
                  {line.quantity}&times; {line.isBundle && <span className="text-navy/50">[Bundle] </span>}
                  {line.name}
                  {line.contributor && <span className="text-navy/50"> · {line.contributor}</span>}
                </span>
                <span>&euro;{(parseFloat(line.price) * line.quantity).toFixed(2)}</span>
              </div>
              {line.constituents && <p className="text-xs text-navy/50 mt-0.5">{line.constituents}</p>}
              {line.notes && <p className="text-xs text-navy/50 italic mt-0.5">"{line.notes}"</p>}
            </li>
          ))}
        </ul>
        <div className="flex justify-between text-sm font-medium text-navy border-t border-navy/10 pt-2">
          <span>Food subtotal (pay on delivery)</span>
          {activeDeal ? (
            <span className="flex items-center gap-1.5">
              <span className="text-price text-navy/40 line-through">&euro;{formatCents(totalCents)}</span>
              <span className="text-price">&euro;{formatCents(totalCents - computeDiscountCents(totalCents, activeDeal))}</span>
            </span>
          ) : (
            <span className="text-price">&euro;{formatCents(totalCents)}</span>
          )}
        </div>
        {/* Same "not silent" treatment as the referral credit further down
            this screen — the deal's name and exact discount stay visible,
            not just a smaller final number. Kept as its own line, entirely
            separate from the service fee Card below. */}
        {activeDeal && (
          <p className="text-xs text-navy/50 mt-1">
            {activeDeal.title} &mdash; &euro;{formatCents(computeDiscountCents(totalCents, activeDeal))} off applied
          </p>
        )}
      </Card>

      <Card className="mb-md">
        <h2 className="text-label text-navy/50 mb-2">Deliver to</h2>
        {group ? (
          // Fixed for a group order — everyone joined expecting this spot.
          <p className="text-sm font-medium text-navy">{dropOffLabel}</p>
        ) : (
          <button
            onClick={() => navigate("/drop-off")}
            className="w-full flex items-center gap-2 rounded-full border border-navy/20 pl-1.5 pr-4 py-1.5 hover:bg-navy/5 transition-colors duration-150"
          >
            <span className="h-6 w-6 rounded-full shrink-0" style={{ backgroundColor: locationColor(selected!) }} />
            <span className="text-sm font-medium text-navy flex-1 text-left">{dropOffLabel}</span>
            <span className="text-sm text-mobility-blue font-medium">Change</span>
          </button>
        )}
      </Card>

      {restaurant && <DeliveryTimePicker restaurantId={restaurant.id} value={slot} onChange={setSlot} />}

      <div className="mb-5">
        <StepProgress currentStep={step} totalSteps={2} />
        <p className="text-label text-navy/40 mt-1.5">
          Step {step + 1} of 2 — {STEP_LABELS[step]}
        </p>
      </div>

      {/* Horizontal slide between steps: both panels sit side by side in a
          nowrap flex row (each panel is the full width of this
          overflow-hidden viewport), and the row translates by one panel-
          width per step. */}
      <div className="overflow-hidden">
        <div className="flex transition-transform duration-[280ms] ease-out" style={{ transform: `translateX(-${step * 100}%)` }}>
          <div className="w-full shrink-0 pr-px">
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

            <Button variant="primary" fullWidth onClick={() => setStep(1)}>
              Continue
            </Button>
          </div>

          <div className="w-full shrink-0 pl-px">
            <Card className="mb-md">
              <h2 className="text-label text-navy/50 mb-3">Service fee (platform only — food isn't charged here)</h2>
              {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

              {!feeConfig && <p className="text-sm text-navy/40 py-4 text-center">Loading…</p>}

              {feeConfig?.credit_available && (
                // No Stripe step at all — a credit fully covers the fee
                // (Stripe can't create a zero-amount PaymentIntent), so
                // this is a direct "place the order" action instead of a
                // payment form. The struck-through original price makes
                // the credit visible/clear here too, not just on the cart.
                <div className="text-center py-2">
                  <p className="flex items-center justify-center gap-2 mb-1">
                    <span className="text-price text-navy/40 line-through">&euro;{(feeConfig.amount / 100).toFixed(2)}</span>
                    <span className="text-display text-navy">FREE</span>
                  </p>
                  <p className="text-sm text-navy/60">Covered by your referral credit.</p>
                </div>
              )}

              {feeConfig && !feeConfig.credit_available && (
                <>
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
                </>
              )}
            </Card>

            {feeConfig?.credit_available && (
              <div className="mb-2">
                <Button variant="primary" fullWidth onClick={placeOrderWithCredit} disabled={loading}>
                  {loading ? "Placing order…" : "Place order"}
                </Button>
              </div>
            )}

            <Button variant="secondary" fullWidth onClick={() => setStep(0)}>
              Back
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
