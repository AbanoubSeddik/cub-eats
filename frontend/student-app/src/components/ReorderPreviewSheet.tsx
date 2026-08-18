import type { ReorderPreview } from "../hooks/useReorder";
import { Button, Sheet } from "./ui";
import { useCart } from "../context/CartContext";

/** The "Add to cart?" confirmation Sheet shared by OrderHistoryScreen's
 * Reorder button and RestaurantsScreen's "usual" shortcut — both drive it
 * off the same useReorder() hook, so this renders identically either way. */
export function ReorderPreviewSheet({
  preview,
  onCancel,
  onConfirm,
}: {
  preview: ReorderPreview | null;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const cart = useCart();

  return (
    <Sheet open={!!preview} onClose={onCancel} title="Add to cart?">
      {preview && (
        <>
          {preview.replacesCart && (
            <p className="text-sm text-diversity-red mb-3">
              This replaces your current cart (items from {cart.restaurant?.name}).
            </p>
          )}
          <ul className="text-sm text-navy/80 space-y-1 mb-3">
            {preview.matched.map(({ item, quantity, notes }) => (
              <li key={item.id}>
                <div className="flex justify-between">
                  <span>
                    {quantity}&times; {item.name}
                  </span>
                  <span>&euro;{item.price}</span>
                </div>
                {notes && <p className="text-xs text-navy/50 italic">"{notes}"</p>}
              </li>
            ))}
          </ul>
          {preview.skipped.length > 0 && (
            <p className="text-sm text-navy/50 mb-4">No longer available: {preview.skipped.join(", ")}</p>
          )}
          <div className="flex gap-2">
            <Button variant="secondary" fullWidth onClick={onCancel}>
              Cancel
            </Button>
            <Button variant="primary" fullWidth onClick={onConfirm}>
              Add to cart
            </Button>
          </div>
        </>
      )}
    </Sheet>
  );
}
