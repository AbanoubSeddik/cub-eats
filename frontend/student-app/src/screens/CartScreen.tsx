import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useCart, cartLineId } from "../context/CartContext";
import { useAuth } from "../context/AuthContext";
import { useDeliveryLocation } from "../context/LocationContext";
import { api } from "../lib/api";
import { computeDiscountCents, formatCents } from "../lib/money";
import { Button, Card } from "../components/ui";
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
        {cart.lines.map((line) => {
          const lineId = cartLineId(line);
          const name = line.kind === "bundle" ? line.bundle.name : line.menuItem.name;
          const price = line.kind === "bundle" ? line.bundle.price : line.menuItem.price;
          return (
            <SwipeableRow
              key={lineId}
              direction="left"
              actionColor="var(--color-diversity-red)"
              actionLabel="Remove"
              onTrigger={() => cart.updateQuantity(lineId, 0)}
            >
              <Card>
                <div className="flex items-center justify-between">
                  <div>
                    {/* Bundle lines get the same Label-scale "Bundle" tag as
                        RestaurantMenuScreen's bundle rows, plus a listing of
                        what's included — it stays itself, never flattened
                        into its constituents as separate lines. */}
                    {line.kind === "bundle" && <p className="text-label text-navy/40">Bundle</p>}
                    <p className="text-base font-medium text-navy">{name}</p>
                    {line.kind === "bundle" && (
                      <p className="text-xs text-navy/50">{line.bundle.items.map((i) => `${i.quantity}× ${i.name}`).join(", ")}</p>
                    )}
                    <p className="text-price text-navy/70">&euro;{price}</p>
                  </div>
                  <div className="flex items-center gap-3">
                    <button
                      onClick={() => cart.updateQuantity(lineId, line.quantity - 1)}
                      className="h-8 w-8 rounded-full border border-navy/20 text-navy flex items-center justify-center hover:bg-navy/5"
                      aria-label="Decrease quantity"
                    >
                      −
                    </button>
                    <span className="w-4 text-center font-medium text-navy">{line.quantity}</span>
                    <button
                      onClick={() => cart.updateQuantity(lineId, line.quantity + 1)}
                      className="h-8 w-8 rounded-full border border-navy/20 text-navy flex items-center justify-center hover:bg-navy/5"
                      aria-label="Increase quantity"
                    >
                      +
                    </button>
                  </div>
                </div>

                {line.kind === "menu_item" &&
                  (editingNoteFor === lineId ? (
                    <div className="mt-2">
                      <textarea
                        value={draftNote}
                        onChange={(e) => setDraftNote(e.target.value)}
                        placeholder="e.g. no onions"
                        rows={2}
                        autoFocus
                        className="w-full rounded-input border border-navy/15 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-mobility-blue/40 focus:border-mobility-blue/40"
                      />
                      <div className="flex gap-2 mt-1.5">
                        <button onClick={() => setEditingNoteFor(null)} className="text-xs text-navy/50 font-medium px-2 py-1">
                          Cancel
                        </button>
                        <button onClick={() => saveNote(lineId)} className="text-xs text-white font-medium bg-navy-solid rounded-full px-3 py-1">
                          Save note
                        </button>
                      </div>
                    </div>
                  ) : line.notes ? (
                    <button onClick={() => startEditingNote(lineId, line.notes)} className="mt-1.5 text-xs text-navy/60 text-left italic">
                      "{line.notes}" &middot; <span className="not-italic font-medium">Edit</span>
                    </button>
                  ) : (
                    <button onClick={() => startEditingNote(lineId, "")} className="mt-1.5 text-xs text-navy/50 font-medium">
                      + Add a note
                    </button>
                  ))}
              </Card>
            </SwipeableRow>
          );
        })}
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
            {activeDeal ? (
              <span className="flex items-center gap-1.5">
                <span className="text-price text-navy/40 line-through">&euro;{formatCents(cart.totalCents)}</span>
                <span className="text-price text-navy font-semibold">&euro;{formatCents(foodTotalCents)}</span>
              </span>
            ) : (
              <span className="text-price text-navy">&euro;{formatCents(cart.totalCents)}</span>
            )}
          </div>
          {/* Deal discount is food price only — a separate line, kept
              visually apart from the service fee below it, so the two
              discounts (this one and the referral credit) are never
              conflated. */}
          {activeDeal && (
            <p className="text-xs text-navy/50 mb-2">
              {activeDeal.title} &mdash; &euro;{formatCents(discountCents)} off applied
            </p>
          )}
          <div className="flex justify-between text-sm text-navy/60 mb-3">
            <span>Service fee {feeConfig?.credit_available ? "(credit applied)" : "(paid now)"}</span>
            {feeConfig === null ? (
              <span className="text-price text-navy">…</span>
            ) : feeConfig.credit_available ? (
              <span className="flex items-center gap-1.5">
                <span className="text-price text-navy/40 line-through">&euro;{formatCents(feeConfig.amount)}</span>
                <span className="text-price text-navy font-semibold">FREE</span>
              </span>
            ) : (
              <span className="text-price text-navy">&euro;{formatCents(feeConfig.amount)}</span>
            )}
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
