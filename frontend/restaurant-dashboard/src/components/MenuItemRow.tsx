import { useState } from "react";
import { api, ApiError } from "../lib/api";
import type { MenuItem } from "../lib/types";
import { Button, Card, Switch } from "./ui";

interface Props {
  token: string;
  item: MenuItem;
  onEdit: () => void;
  onUpdated: (item: MenuItem) => void;
  onRemoved: (id: number) => void;
}

export function MenuItemRow({ token, item, onEdit, onUpdated, onRemoved }: Props) {
  const [toggling, setToggling] = useState(false);
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggleAvailable = async () => {
    setToggling(true);
    setError(null);
    try {
      const updated = await api.updateMenuItem(token, item.id, { is_available: !item.is_available });
      onUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't update this item. Try again.");
    } finally {
      setToggling(false);
    }
  };

  const remove = async () => {
    setRemoving(true);
    setError(null);
    try {
      await api.deleteMenuItem(token, item.id);
      onRemoved(item.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't remove this item. Try again.");
      setRemoving(false);
    }
  };

  return (
    <Card className="flex flex-col gap-2">
      {item.image_url && <img src={item.image_url} alt={item.name} className="w-full h-28 object-cover rounded-lg" />}

      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-base font-medium text-navy">{item.name}</p>
          <p className="text-price text-navy/70">&euro;{item.price}</p>
        </div>
        <Switch checked={item.is_available} onChange={toggleAvailable} disabled={toggling} label={`${item.name} available`} />
      </div>

      {error && <p className="text-sm text-diversity-red">{error}</p>}

      {confirmingRemove ? (
        <div className="flex gap-2 mt-1">
          <Button variant="secondary" fullWidth onClick={() => setConfirmingRemove(false)} disabled={removing}>
            Cancel
          </Button>
          <Button variant="danger" fullWidth onClick={remove} disabled={removing}>
            {removing ? "Removing…" : "Confirm remove"}
          </Button>
        </div>
      ) : (
        <div className="flex gap-3 mt-1">
          <button onClick={onEdit} className="text-sm font-medium text-mobility-blue">
            Edit
          </button>
          <button onClick={() => setConfirmingRemove(true)} className="text-sm font-medium text-diversity-red">
            Remove
          </button>
        </div>
      )}
    </Card>
  );
}
