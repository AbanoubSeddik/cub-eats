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
import { ErrorBoundary } from "../components/ErrorBoundary";
import { PaymentFormFallback, StripeLoadGuard } from "../components/PaymentFormFallback";
import { DevCrashProbe } from "../lib/devCrash";
import { DeliveryTimePicker } from "../components/DeliveryTimePicker";
import { slotPayload, type SlotChoice } from "../lib/slotTime";
import { StepProgress } from "../components/StepProgress";
import { Button, Card } from "../components/ui";
import { useTheme } from "../context/ThemeContext";
import type { ActiveDeal, CreatePaymentIntentResponse, GroupState, PaymentConfigResponse, PaymentMode } from "../lib/types";
import { groupDropOffLabel } from "./GroupScreen";
import { orderSourceFor } from "./RestaurantLinkScreen";

const STEP_LABELS = ["Payment method", "Payment"];

// The three choices, in display order. "online" is only offered when the
// restaurant can take card payments through Stripe (accepts_online_payment);
// otherwise the step looks exactly as before (cash/card).
const METHOD_LABELS: Record<PaymentMethod, { title: string; hint: string }> = {
  online: { title: "Pay now in the app", hint: "Card, Apple Pay or Google Pay" },
  cash: { title: "Cash on delivery", hint: "Pay the driver in cash" },
  card: { title: "Card on delivery", hint: "Pay the driver by card" },
};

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
  // One PaymentIntent per payment mode: changing between "Pay now" and an
  // on-delivery method needs a differently priced intent, so the cached
  // one is keyed by mode. An unconfirmed intent left behind is harmless
  // (never authorized; the backend sweep cancels it).
  const [checkout, setCheckout] = useState<{
    mode: PaymentMode;
    intent: CreatePaymentIntentResponse;
    stripePromise: Promise<Stripe | null>;
  } | null>(null);
  // Bumped by the payment boundary's "Try again": re-keys the boundary (so
  // Elements + PaymentElement re-mount from scratch) after swapping in a
  // fresh loadStripe() promise (stripe-js clears a failed load, so this
  // genuinely re-fetches Stripe.js). Cart and intent are untouched.
  const [paymentAttempt, setPaymentAttempt] = useState(0);
  const [acceptsOnline, setAcceptsOnline] = useState(false);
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
  // Whether "Pay now" can be offered — read fresh from the public menu
  // endpoint rather than the (possibly stale, localStorage-persisted) cart
  // restaurant. Falls back to on-delivery only on any error.
  useEffect(() => {
    if (!restaurantId) return;
    api
      .getRestaurantMenu(restaurantId)
      .then((menu) => setAcceptsOnline(!!menu.accepts_online_payment))
      .catch(() => setAcceptsOnline(false));
  }, [restaurantId]);
  useEffect(() => {
    if (!acceptsOnline && paymentMethod === "online") setPaymentMethod("cash");
  }, [acceptsOnline, paymentMethod]);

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
  // tap — arriving at the step IS the action now. The server prices it:
  // the service fee for cash/card, food + fee for "Pay now". Skipped only
  // for a cash/card order whose fee a referral credit covers (nothing is
  // charged online at all) — that branch renders its own "Place order"
  // button. "Pay now" with a credit still needs an intent (food only).
  const mode: PaymentMode = paymentMethod === "online" ? "pay_now" : "service_fee";
  const needsIntent = !!feeConfig && (mode === "pay_now" || !feeConfig.credit_available);
  const cartItemsPayload = cart.lines.map((line) =>
    line.kind === "bundle"
      ? { bundle_id: line.bundle.id, quantity: line.quantity }
      : { menu_item_id: line.menuItem.id, quantity: line.quantity, notes: line.notes },
  );
  const cartKey = JSON.stringify(cartItemsPayload);
  useEffect(() => {
    // Guard only checks `checkout`, not `loading`: under StrictMode's dev
    // double-invoke, the first effect instance's cleanup fires almost
    // immediately (well before its request resolves) and sets that
    // instance's own `cancelled` flag — if the guard here also checked
    // `loading`, the second (real, surviving) instance would see it
    // already true from the first's now-abandoned setLoading(true) and
    // never fire its own request, permanently wedging the screen on
    // "Starting payment…" with no request left to resolve it.
    if (step !== 1 || !auth || !restaurantId || !needsIntent) return;
    if (checkout && checkout.mode === mode) return;
    let cancelled = false;
    setLoading(true);
    const request = groupCode
      ? api.createGroupPaymentIntent(auth.token, groupCode, mode)
      : api.createPaymentIntent(auth.token, {
          mode,
          restaurant_id: restaurantId,
          ...(mode === "pay_now" ? { items: JSON.parse(cartKey) } : {}),
        });
    request
      .then((intent) => {
        if (cancelled) return;
        setCheckout({ mode, intent, stripePromise: loadStripe(intent.publishable_key) });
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
  }, [step, checkout, mode, needsIntent, auth, restaurantId, groupCode, cartKey]);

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
        source: orderSourceFor(group.restaurant.id),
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
      source: orderSourceFor(cart.restaurant.id),
      ...slotPayload(slot),
      items: cartItemsPayload,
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

  // Placement failed after authorization: the server already released
  // that intent, so drop it — the effect above starts a fresh one.
  const onPlacementFailed = (message: string) => {
    setError(message);
    setCheckout(null);
  };

  const dropOffLabel = group ? groupDropOffLabel(group) : locationLabel(selected!);
  const restaurantName = restaurant?.name ?? "the restaurant";
  const discountCents = activeDeal ? computeDiscountCents(totalCents, activeDeal) : 0;
  const payNow = paymentMethod === "online";
  const payNowIntent = payNow && checkout?.mode === "pay_now" ? checkout.intent : null;
  const methods: PaymentMethod[] = acceptsOnline ? ["online", "cash", "card"] : ["cash", "card"];
  const chooseMethod = (method: PaymentMethod) => {
    setPaymentMethod(method);
    setError(null);
  };

  return (
    <div className="px-page py-page pb-8">
      <h1 className="text-title text-navy mb-3">{group ? "Group checkout" : "Checkout"}</h1>
      {group && (
        <p className="text-sm text-navy/60 -mt-2 mb-3">
          You place one order for all {group.members.length}.{" "}
          {payNow
            ? "You pay for everyone now — use the per-person subtotals on the group screen to settle up."
            : "You pay the service fee; everyone pays their own food on delivery."}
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
          <span>Food subtotal {payNow ? "" : "(pay on delivery)"}</span>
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
              <h2 className="text-label text-navy/50 mb-2">How do you want to pay?</h2>
              {/* Vertical choice list (was two chips) — three options with
                  a one-line hint each read better stacked. Same Navy-solid
                  selected state as before: a choice, not the screen's CTA. */}
              <div className="flex flex-col gap-2" role="radiogroup" aria-label="Payment method">
                {methods.map((method) => (
                  <button
                    key={method}
                    role="radio"
                    aria-checked={paymentMethod === method}
                    onClick={() => chooseMethod(method)}
                    className={`w-full text-left px-4 py-2.5 rounded-2xl border transition-colors duration-150 ${
                      paymentMethod === method ? "bg-navy-solid text-white border-transparent" : "text-navy border-navy/20"
                    }`}
                  >
                    <span className="block text-sm font-medium">{METHOD_LABELS[method].title}</span>
                    <span className={`block text-xs ${paymentMethod === method ? "text-white/70" : "text-navy/50"}`}>
                      {METHOD_LABELS[method].hint}
                    </span>
                  </button>
                ))}
              </div>
              <p className="text-xs text-navy/50 mt-2">
                The service fee is the same whichever way you pay.
              </p>
            </Card>

            <Button variant="primary" fullWidth onClick={() => setStep(1)}>
              Continue
            </Button>
          </div>

          <div className="w-full shrink-0 pl-px">
            <Card className="mb-md">
              <h2 className="text-label text-navy/50 mb-3">
                {payNow ? "Pay now" : "Service fee (platform only — food isn't charged here)"}
              </h2>
              {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

              {!feeConfig && <p className="text-sm text-navy/40 py-4 text-center">Loading…</p>}

              {payNow && feeConfig && (
                // Breakdown from the server's own pricing once the intent
                // exists (authoritative), the client preview before that.
                <div className="mb-3 text-sm text-navy/80">
                  <div className="flex justify-between">
                    <span>Food from {restaurantName}</span>
                    <span className="text-price">
                      &euro;{formatCents(payNowIntent?.food_net ?? totalCents - discountCents)}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span>CUB Eats service fee</span>
                    <span className="text-price">
                      {(payNowIntent?.service_fee ?? (feeConfig.credit_available ? 0 : feeConfig.amount)) === 0 ? (
                        <>
                          <span className="text-navy/40 line-through mr-1">&euro;{formatCents(feeConfig.amount)}</span>FREE
                        </>
                      ) : (
                        <>&euro;{formatCents(payNowIntent?.service_fee ?? feeConfig.amount)}</>
                      )}
                    </span>
                  </div>
                  {payNowIntent && (
                    <div className="flex justify-between font-medium text-navy border-t border-navy/10 pt-1.5 mt-1.5">
                      <span>Total</span>
                      <span className="text-price">&euro;{formatCents(payNowIntent.amount)}</span>
                    </div>
                  )}
                  {/* Seller-of-record copy: the restaurant sells the food
                      (destination charge on_behalf_of the restaurant — its
                      name is on the card statement), CUB Eats only the
                      service. And the authorize-then-capture promise. */}
                  <p className="text-xs text-navy/50 mt-2">
                    {restaurantName} is the seller of the food — that money goes straight to them. CUB Eats only
                    charges the service fee. Your card is charged only when {restaurantName} accepts your order; if they
                    don't, the hold is released and nothing is taken.
                  </p>
                </div>
              )}

              {!payNow && feeConfig?.credit_available && (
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

              {!payNow && needsIntent && (
                <p className="text-xs text-navy/50 mb-3">
                  Your card is charged only when {restaurantName} accepts your order; if they don't, nothing is taken.
                </p>
              )}

              {needsIntent && (
                <>
                  {loading && !checkout && <p className="text-sm text-navy/40 py-4 text-center">Starting payment…</p>}
                  {checkout && checkout.mode === mode && (
                    // Stripe Elements ships its own default (light) appearance —
                    // without this, the card/wallet inputs would render as a
                    // plain white box regardless of app theme. "night" is
                    // Stripe's own dark preset, not a hand-tuned one.
                    // Keyed by intent too: a fresh intent after a failed
                    // placement needs a fresh Elements instance.
                    <ErrorBoundary
                      key={paymentAttempt}
                      source="payment-boundary"
                      fallback={() => (
                        <PaymentFormFallback
                          onRetry={() => {
                            setCheckout((c) => (c ? { ...c, stripePromise: loadStripe(c.intent.publishable_key) } : c));
                            setPaymentAttempt((n) => n + 1);
                          }}
                          onPayOnDelivery={
                            payNow
                              ? () => {
                                  chooseMethod("cash");
                                  setPaymentAttempt((n) => n + 1);
                                }
                              : undefined
                          }
                        />
                      )}
                    >
                    <StripeLoadGuard stripePromise={checkout.stripePromise} />
                    <Elements
                      key={`${theme}-${checkout.intent.payment_intent_id}`}
                      stripe={checkout.stripePromise}
                      options={{ clientSecret: checkout.intent.client_secret, appearance: { theme: theme === "dark" ? "night" : "stripe" } }}
                    >
                      <DevCrashProbe scope="payment" />
                      <PaymentStep
                        onAuthorized={placeOrder}
                        onPlacementFailed={onPlacementFailed}
                        submitLabel={payNow ? `Pay €${formatCents(checkout.intent.amount)} & place order` : "Pay fee & place order"}
                      />
                    </Elements>
                    </ErrorBoundary>
                  )}
                </>
              )}
            </Card>

            {!payNow && feeConfig?.credit_available && (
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
