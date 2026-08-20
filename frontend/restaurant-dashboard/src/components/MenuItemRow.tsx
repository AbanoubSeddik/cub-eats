import { useState } from "react";
import { useTranslation } from "react-i18next";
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
  const { t } = useTranslation();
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
      setError(err instanceof ApiError ? err.detail : t("menuItemRow.updateError"));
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
      setError(err instanceof ApiError ? err.detail : t("menuItemRow.removeError"));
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
        <Switch checked={item.is_available} onChange={toggleAvailable} disabled={toggling} label={t("menuItemRow.availableLabel", { name: item.name })} />
      </div>

      {error && <p className="text-sm text-diversity-red">{error}</p>}

      {confirmingRemove ? (
        <div className="flex gap-2 mt-1">
          <Button variant="secondary" fullWidth onClick={() => setConfirmingRemove(false)} disabled={removing}>
            {t("common.cancel")}
          </Button>
          <Button variant="danger" fullWidth onClick={remove} disabled={removing}>
            {removing ? t("common.removing") : t("common.confirmRemove")}
          </Button>
        </div>
      ) : (
        <div className="flex gap-3 mt-1">
          <button onClick={onEdit} className="text-sm font-medium text-mobility-blue">
            {t("common.edit")}
          </button>
          <button onClick={() => setConfirmingRemove(true)} className="text-sm font-medium text-diversity-red">
            {t("common.remove")}
          </button>
        </div>
      )}
    </Card>
  );
}
