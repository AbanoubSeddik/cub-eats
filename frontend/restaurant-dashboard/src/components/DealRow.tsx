import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Deal } from "../lib/types";
import { scheduleStatus } from "../lib/schedule";
import { Button, Card } from "./ui";

interface Props {
  token: string;
  deal: Deal;
  onEdit: () => void;
  onRemoved: (id: number) => void;
}

function discountLabel(deal: Deal, t: (key: string, opts?: Record<string, unknown>) => string): string {
  return deal.discount_type === "percentage"
    ? t("dealRow.percentOff", { value: deal.discount_value })
    : t("dealRow.amountOff", { value: deal.discount_value });
}

export function DealRow({ token, deal, onEdit, onRemoved }: Props) {
  const { t } = useTranslation();
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Deal always has both starts_at/ends_at (unlike Bundle), so this is
  // never actually null in practice — the null case only exists for
  // scheduleStatus's Bundle caller.
  const status = scheduleStatus(deal.starts_at, deal.ends_at, t);

  const remove = async () => {
    setRemoving(true);
    setError(null);
    try {
      await api.deleteDeal(token, deal.id);
      onRemoved(deal.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("dealRow.removeError"));
      setRemoving(false);
    }
  };

  return (
    <Card className="flex flex-col gap-1.5">
      <p className="text-base font-medium text-navy">{deal.title}</p>
      <p className="text-sm text-navy/70">{discountLabel(deal, t)}</p>
      {status && <p className={`text-xs ${status.className}`}>{status.label}</p>}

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
