import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, type GroupLineInput } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { useCart } from "../context/CartContext";
import { locationColor, locationLabel, useDeliveryLocation } from "../context/LocationContext";
import { slotPayload, type SlotChoice } from "../lib/slotTime";
import { DeliveryTimePicker } from "./DeliveryTimePicker";
import { Button, Sheet } from "./ui";

/**
 * "Order with friends" — starts a group order (shared cart) for this
 * restaurant. The host picks the drop-off (their current one, changeable)
 * and optionally a delivery slot; anything already in their solo cart for
 * this restaurant moves into the group cart as their own lines, so
 * starting a group mid-order never loses work.
 */
export function StartGroupSheet({
  open,
  onClose,
  restaurant,
}: {
  open: boolean;
  onClose: () => void;
  restaurant: { id: number; name: string };
}) {
  const { auth } = useAuth();
  const cart = useCart();
  const { selected } = useDeliveryLocation();
  const navigate = useNavigate();
  const [slot, setSlot] = useState<SlotChoice>(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const carriedLines = cart.restaurant?.id === restaurant.id ? cart.lines : [];

  const create = async () => {
    if (!auth || !selected) return;
    setCreating(true);
    setError(null);
    const items: GroupLineInput[] = carriedLines.map((line) =>
      line.kind === "bundle"
        ? { bundle_id: line.bundle.id, quantity: line.quantity }
        : { menu_item_id: line.menuItem.id, quantity: line.quantity, notes: line.notes },
    );
    try {
      const group = await api.createGroup(auth.token, {
        restaurant_id: restaurant.id,
        ...(selected.kind === "custom"
          ? { custom_lat: selected.lat, custom_lng: selected.lng, custom_address: selected.address }
          : { drop_point_id: selected.dropPoint.id }),
        ...slotPayload(slot),
        items,
      });
      if (carriedLines.length) cart.clear();
      navigate(`/g/${group.code}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't start the group order. Try again.");
      setCreating(false);
    }
  };

  return (
    <Sheet open={open} onClose={onClose} title="Order with friends">
      <p className="text-body text-navy/70 mb-4">
        Everyone adds their own food to one shared cart. You pay the service fee and place one order from {restaurant.name};
        everyone pays their food on delivery as usual.
      </p>

      <h3 className="text-label text-navy/50 mb-2">Deliver to</h3>
      {selected ? (
        <button
          onClick={() => navigate("/drop-off", { state: { returnTo: `/restaurants/${restaurant.id}` } })}
          className="w-full mb-4 flex items-center gap-2 rounded-full border border-navy/20 pl-1.5 pr-4 py-1.5 hover:bg-navy/5"
        >
          <span className="h-6 w-6 rounded-full shrink-0" style={{ backgroundColor: locationColor(selected) }} />
          <span className="text-sm font-medium text-navy flex-1 text-left">{locationLabel(selected)}</span>
          <span className="text-sm text-navy/60 font-medium">Change</span>
        </button>
      ) : (
        <div className="mb-4">
          <Button variant="secondary" fullWidth onClick={() => navigate("/drop-off", { state: { returnTo: `/restaurants/${restaurant.id}` } })}>
            Choose a drop-off first
          </Button>
        </div>
      )}

      <DeliveryTimePicker restaurantId={restaurant.id} value={slot} onChange={setSlot} />

      {carriedLines.length > 0 && (
        <p className="text-sm text-navy/60 mb-3">Your {cart.itemCount} cart item{cart.itemCount > 1 ? "s" : ""} will move into the group cart.</p>
      )}
      {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

      <Button variant="primary" fullWidth onClick={create} disabled={!selected || creating}>
        {creating ? "Starting…" : "Start group order"}
      </Button>
    </Sheet>
  );
}
