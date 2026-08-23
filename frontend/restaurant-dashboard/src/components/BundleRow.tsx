import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Bundle } from "../lib/types";
import { scheduleStatus } from "../lib/schedule";
import { Button, Card, Switch } from "./ui";

interface Props {
  token: string;
  bundle: Bundle;
  onEdit: () => void;
  onUpdated: (bundle: Bundle) => void;
  onRemoved: (id: number) => void;
}

export function BundleRow({ token, bundle, onEdit, onUpdated, onRemoved }: Props) {
  const { t } = useTranslation();
  const [toggling, setToggling] = useState(false);
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // null (most bundles) means no time-limited window — see the backend's
  // models.Bundle docstring — nothing extra to show, same as before this
  // feature existed.
  const status = scheduleStatus(bundle.starts_at, bundle.ends_at, t);

  const toggleAvailable = async () => {
    setToggling(true);
    setError(null);
    try {
      const updated = await api.updateBundle(token, bundle.id, { is_available: !bundle.is_available });
      onUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("bundleRow.updateError"));
    } finally {
      setToggling(false);
    }
  };

  const remove = async () => {
    setRemoving(true);
    setError(null);
    try {
      await api.deleteBundle(token, bundle.id);
      onRemoved(bundle.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("bundleRow.removeError"));
      setRemoving(false);
    }
  };

  return (
    <Card className="flex flex-col gap-2">
      {bundle.image_url && <img src={bundle.image_url} alt={bundle.name} className="w-full h-28 object-cover rounded-lg" />}

      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-base font-medium text-navy">{bundle.name}</p>
          <p className="text-price text-navy/70">&euro;{bundle.price}</p>
          {status && <p className={`text-xs ${status.className}`}>{status.label}</p>}
        </div>
        <Switch
          checked={bundle.is_available}
          onChange={toggleAvailable}
          disabled={toggling}
          label={t("bundleRow.availableLabel", { name: bundle.name })}
        />
      </div>

      <ul className="text-xs text-navy/60 space-y-0.5">
        {bundle.items.map((item) => (
          <li key={item.menu_item_id}>
            {item.quantity}&times; {item.name}
          </li>
        ))}
      </ul>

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
