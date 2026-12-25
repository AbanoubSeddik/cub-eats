import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useCart, cartLineId } from "../context/CartContext";
import { useAuth } from "../context/AuthContext";
import { useDeliveryLocation } from "../context/LocationContext";
import { api } from "../lib/api";
import { computeDiscountCents, formatCents } from "../lib/money";
import { Button } from "../components/ui";
import { QuantityStepper } from "../components/QuantityStepper";
import { EmptyState } from "../components/EmptyState";
import { RestaurantAvatar } from "../components/RestaurantAvatar";
import { haptic } from "../lib/haptics";
import { SwipeableRow } from "../components/SwipeableRow";
import type { ActiveDeal, PaymentConfigResponse } from "../lib/types";

export function CartScreen() {
  const cart = useCart();
  // Auth is guaranteed here — RequireAuth gates the whole app now, login
  // happens before this screen is ever reachable. Still read from context
  // for the "Logged in as X / Log out" line and the token checkout needs.
  const { auth, logout } = useAuth();
  const { selected } = useDeliveryLocation();
  const navigate = useNavigate();
  const [feeConfig, setFeeConfig] = useState<PaymentConfigResponse | null>(null);
  const [activeDeal, setActiveDeal] = useState<ActiveDeal | null>(null);
  // Notes live here in the cart, not on the menu row — the one-tap Add
  // flow (RestaurantMenuScreen's Add button, swipe-to-add) stays exactly
  // as fast as it was, with zero new UI in its path. Editable up until
  // checkout, matching the spec, since the cart is the one place a line
  // exists continuously from add to order placement. Bundle lines don't
  // get note UI at all — see CartContext's BundleCartLine.
  const [editingNoteFor, setEditingNoteFor] = useState<string | null>(null);
  const [draftNote, setDraftNote] = useState("");

  useEffect(() => {
    if (!auth) return;
    api.getPaymentConfig(auth.token).then(setFeeConfig).catch(() => {});
  }, [auth]);

  // Deal discount is food price only — entirely separate from the service
  // fee above. Re-fetched whenever the cart's restaurant changes (not just
  // on mount), same as feeConfig, so switching carts never shows a stale
  // deal from a different restaurant.
  useEffect(() => {
    if (!cart.restaurant) {
      setActiveDeal(null);
      return;
    }
    api
      .getActiveDeal(cart.restaurant.id)
      .then((r) => setActiveDeal(r.active_deal))
      .catch(() => setActiveDeal(null));
  }, [cart.restaurant]);

  const discountCents = activeDeal ? computeDiscountCents(cart.totalCents, activeDeal) : 0;
  const foodTotalCents = cart.totalCents - discountCents;

  const startEditingNote = (lineId: string, currentNote: string) => {
    setDraftNote(currentNote);
    setEditingNoteFor(lineId);
  };

  const saveNote = (lineId: string) => {
    cart.updateNotes(lineId, draftNote.trim());
    setEditingNoteFor(null);
  };

  if (cart.lines.length === 0) {
    return (
      <div className="px-page pt-6">
        <EmptyState
          title="Your cart is empty"
          body="Add something tasty and it'll show up here."
          action={
            <Button variant="primary" onClick={() => navigate("/restaurants")}>
              Find something to eat
            </Button>
          }
        />
      </div>
    );
  }

  const feeDueCents = feeConfig && !feeConfig.credit_available ? feeConfig.amount : 0;

  return (
    <div className="px-page pt-2 pb-28">
      <h1 className="text-title text-ink">Your cart</h1>
      {cart.restaurant && (
        <Link to={`/restaurants/${cart.restaurant.id}`} className="pressable mt-3 mb-4 flex items-center gap-3">
          <RestaurantAvatar name={cart.restaurant.name} imageUrl={cart.restaurant.image_url} size={40} />
          <span className="flex-1 min-w-0">
            <span className="block font-semibold text-ink truncate">{cart.restaurant.name}</span>
            <span className="block text-xs text-ink/55">Add more from the menu</span>
          </span>
        </Link>
      )}

      <div className="rounded-card bg-surface shadow-card overflow-hidden divide-y divide-ink/8">
        {cart.lines.map((line) => {
          const lineId = cartLineId(line);
          const name = line.kind === "bundle" ? line.bundle.name : line.menuItem.name;
          const price = line.kind === "bundle" ? line.bundle.price : line.menuItem.price;
          return (
            <SwipeableRow
              key={lineId}
              direction="left"
              actionColor="var(--color-bad)"
              actionLabel="Remove"
              flat
              onTrigger={() => {
                haptic("warning");
                cart.updateQuantity(lineId, 0);
              }}
            >
              <div className="bg-surface px-4 py-3.5">
                <div className="flex items-center gap-3">
                  <div className="flex-1 min-w-0">
                    {/* A bundle stays itself (never flattened into its
                        constituents as separate lines). */}
                    {line.kind === "bundle" && <p className="text-xs font-semibold text-signal-ink">Combo</p>}
                    <p className="font-semibold text-ink">{name}</p>
                    {line.kind === "bundle" && (
                      <p className="text-xs text-ink/55">{line.bundle.items.map((i) => `${i.quantity}× ${i.name}`).join(", ")}</p>
                    )}
                    <p className="text-price text-ink/75 mt-0.5">&euro;{price}</p>
                  </div>
                  <QuantityStepper
                    tone="quiet"
                    label={name}
                    quantity={line.quantity}
                    onIncrement={() => {
                      haptic("tap");
                      cart.updateQuantity(lineId, line.quantity + 1);
                    }}
                    onDecrement={() => cart.updateQuantity(lineId, line.quantity - 1)}
                  />
                </div>

                {line.kind === "menu_item" &&
                  (editingNoteFor === lineId ? (
                    <div className="mt-2.5">
                      <textarea
                        value={draftNote}
                        onChange={(e) => setDraftNote(e.target.value)}
                        placeholder="e.g. no onions"
                        aria-label={`Note for ${name}`}
                        rows={2}
                        autoFocus
                        className="w-full rounded-input bg-sunken px-3.5 py-2.5 text-base text-ink placeholder:text-ink/45 border border-transparent focus:outline-none focus:bg-surface focus:border-signal"
                      />
                      <div className="flex gap-2 mt-2">
                        <Button variant="ghost" size="sm" onClick={() => setEditingNoteFor(null)}>
                          Cancel
                        </Button>
                        <Button variant="ink" size="sm" onClick={() => saveNote(lineId)}>
                          Save note
                        </Button>
                      </div>
                    </div>
                  ) : line.notes ? (
                    <button
                      onClick={() => startEditingNote(lineId, line.notes)}
                      className="mt-2 inline-flex min-h-11 items-center gap-1.5 rounded-full bg-sticker/45 px-3 text-sm text-ink text-start"
                    >
                      <span className="italic">&ldquo;{line.notes}&rdquo;</span>
                      <span className="font-semibold underline underline-offset-2">Edit</span>
                    </button>
                  ) : (
                    <button onClick={() => startEditingNote(lineId, "")} className="mt-1 min-h-11 text-sm font-semibold text-ink/60">
                      + Add a note
                    </button>
                  ))}
              </div>
            </SwipeableRow>
          );
        })}
      </div>
      <p className="mt-2 text-center text-xs text-ink/45">Swipe a line left to remove it.</p>

      {/* Receipt: food (paid to the restaurant), deal, service fee. */}
      <div className="mt-5 rounded-card bg-surface shadow-card">
        <div className="px-4 pt-4 pb-3 space-y-2 text-sm">
          <div className="flex justify-between gap-3 text-ink/70">
            <span>Food</span>
            {activeDeal ? (
              <span className="flex items-center gap-1.5">
                <span className="text-price text-ink/40 line-through">&euro;{formatCents(cart.totalCents)}</span>
                <span className="text-price text-ink">&euro;{formatCents(foodTotalCents)}</span>
              </span>
            ) : (
              <span className="text-price text-ink">&euro;{formatCents(cart.totalCents)}</span>
            )}
          </div>
          {/* Deal discount is food price only — its own line, kept apart
              from the service fee so the two are never conflated. */}
          {activeDeal && (
            <div className="flex justify-between items-center gap-3">
              <span className="inline-flex items-center rounded-full bg-sticker text-on-sticker px-2.5 py-0.5 text-xs font-bold">
                {activeDeal.title}
              </span>
              <span className="text-price text-ok">&minus;&euro;{formatCents(discountCents)} off applied</span>
            </div>
          )}
          <div className="flex justify-between gap-3 text-ink/70">
            <span>Service fee{feeConfig?.credit_available ? " (credit applied)" : ""}</span>
            {feeConfig === null ? (
              <span className="text-price text-ink">…</span>
            ) : feeConfig.credit_available ? (
              <span className="flex items-center gap-1.5">
                <span className="text-price text-ink/40 line-through">&euro;{formatCents(feeConfig.amount)}</span>
                <span className="text-price text-ok">FREE</span>
              </span>
            ) : (
              <span className="text-price text-ink">&euro;{formatCents(feeConfig.amount)}</span>
            )}
          </div>
        </div>
        <div className="mx-4 border-t-2 border-dashed border-ink/12" />
        <div className="flex justify-between items-baseline px-4 pt-3.5 pb-1">
          <span className="font-semibold text-ink">Total</span>
          <span className="text-[1.375rem] font-extrabold tracking-[-0.03em] tabular-nums text-ink">&euro;{formatCents(foodTotalCents + feeDueCents)}</span>
        </div>
        <p className="px-4 pb-4 text-xs text-ink/55">Pay in the app, or food in cash/card at the door — you choose at checkout.</p>
      </div>

      {auth && (
        <div className="mt-4 flex items-center justify-between text-xs text-ink/50">
          <span>Logged in as {auth.phoneNumber}</span>
          <button onClick={logout} className="min-h-11 px-2 font-semibold text-ink/70">
            Log out
          </button>
        </div>
      )}

      {/* Drop-off is a dedicated step, reached from here when nothing's
          chosen yet — a returning student with a remembered drop-off skips
          straight to checkout. Floats just above the tab dock. */}
      <div className="fixed inset-x-0 z-30 mx-auto max-w-2xl px-page" style={{ bottom: "calc(var(--dock-space) + 0.25rem)" }}>
        <Button variant="primary" size="lg" fullWidth onClick={() => navigate(selected ? "/checkout" : "/drop-off")}>
          {selected ? "Checkout" : "Choose drop-off"}
        </Button>
      </div>
    </div>
  );
}
