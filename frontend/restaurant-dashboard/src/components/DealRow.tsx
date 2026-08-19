import { useState } from "react";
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

function dealStatus(deal: Deal): { label: string; className: string } {
  const now = new Date();
  const starts = new Date(deal.starts_at);
  const ends = new Date(deal.ends_at);
  if (now < starts) return { label: `Starts ${dateFormatter.format(starts)}`, className: "text-navy/50" };
  if (now > ends) return { label: "Ended", className: "text-navy/30" };
  return { label: `Active until ${dateFormatter.format(ends)}`, className: "text-healthy-green font-medium" };
}

function discountLabel(deal: Deal): string {
  return deal.discount_type === "percentage" ? `${deal.discount_value}% off` : `€${deal.discount_value} off`;
}

export function DealRow({ token, deal, onEdit, onRemoved }: Props) {
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const status = dealStatus(deal);

  const remove = async () => {
    setRemoving(true);
    setError(null);
    try {
      await api.deleteDeal(token, deal.id);
      onRemoved(deal.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't remove this deal. Try again.");
      setRemoving(false);
    }
  };

  return (
    <Card className="flex flex-col gap-1.5">
      <p className="text-base font-medium text-navy">{deal.title}</p>
      <p className="text-sm text-navy/70">{discountLabel(deal)}</p>
      <p className={`text-xs ${status.className}`}>{status.label}</p>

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
