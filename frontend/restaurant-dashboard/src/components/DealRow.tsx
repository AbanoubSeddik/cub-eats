import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Deal } from "../lib/types";
import { Button, Card } from "./ui";

interface Props {
  token: string;
  deal: Deal;
  onEdit: () => void;
  onRemoved: (id: number) => void;
}

const dateFormatter = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

// `t` passed in rather than called via a hook here — this stays a plain
// function (not a component), so it can't call useTranslation() itself.
function dealStatus(deal: Deal, t: (key: string, opts?: Record<string, unknown>) => string): { label: string; className: string } {
  const now = new Date();
  const starts = new Date(deal.starts_at);
  const ends = new Date(deal.ends_at);
  if (now < starts) return { label: t("dealRow.startsAt", { date: dateFormatter.format(starts) }), className: "text-navy/50" };
  if (now > ends) return { label: t("dealRow.ended"), className: "text-navy/30" };
  return { label: t("dealRow.activeUntil", { date: dateFormatter.format(ends) }), className: "text-healthy-green font-medium" };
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
  const status = dealStatus(deal, t);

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
      <p className={`text-xs ${status.className}`}>{status.label}</p>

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
