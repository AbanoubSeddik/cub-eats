import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { SlotOccurrence } from "../lib/types";
import { Card } from "./ui";
import { formatSlot, sameOccurrence, type SlotChoice } from "../lib/slotTime";

// Refetch cadence — an occurrence silently disappears once its cutoff
// passes, and the student may sit on checkout for a while.
const REFRESH_MS = 60_000;

/**
 * "When?" picker: ASAP (default, the pre-slots behaviour) or one of the
 * restaurant's upcoming batched delivery slots. Renders nothing at all
 * when the restaurant has no slots — checkout looks exactly as before.
 *
 * If the currently selected occurrence drops out of the list (cutoff
 * passed while the student was deciding), the choice resets to ASAP and
 * the student is told, rather than letting the server reject it after
 * payment. The server still re-validates regardless.
 */
export function DeliveryTimePicker({
  restaurantId,
  value,
  onChange,
}: {
  restaurantId: number;
  value: SlotChoice;
  onChange: (choice: SlotChoice) => void;
}) {
  const [slots, setSlots] = useState<SlotOccurrence[] | null>(null);
  const [expiredNotice, setExpiredNotice] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      api
        .getRestaurantSlots(restaurantId)
        .then((list) => {
          if (!cancelled) setSlots(list);
        })
        .catch(() => {
          if (!cancelled) setSlots((prev) => prev ?? []);
        });
    load();
    const interval = setInterval(load, REFRESH_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [restaurantId]);

  useEffect(() => {
    if (!slots || !value) return;
    if (!slots.some((s) => sameOccurrence(s, value))) {
      onChange(null);
      setExpiredNotice(true);
    }
  }, [slots, value, onChange]);

  if (!slots || (slots.length === 0 && !value)) return null;

  const chip = (selected: boolean) =>
    `shrink-0 px-3.5 py-2 rounded-full text-sm font-medium border transition-colors duration-150 ${
      selected ? "bg-navy-solid text-white border-transparent" : "text-navy/70 border-navy/20"
    }`;

  return (
    <Card className="mb-md">
      <h2 className="text-label text-navy/50 mb-2">Delivery time</h2>
      <div className="flex gap-2 overflow-x-auto pb-1 -mx-1 px-1">
        <button onClick={() => onChange(null)} className={chip(value === null)}>
          ASAP
        </button>
        {slots.map((slot) => (
          <button
            key={`${slot.slot_id}-${slot.scheduled_for}`}
            onClick={() => {
              setExpiredNotice(false);
              onChange(slot);
            }}
            className={chip(sameOccurrence(slot, value))}
          >
            {formatSlot(slot.scheduled_for)}
          </button>
        ))}
      </div>
      {value && (
        <p className="text-xs text-navy/50 mt-1.5">
          Delivered with the {formatSlot(value.scheduled_for)} batch. The restaurant still confirms your order right away.
        </p>
      )}
      {expiredNotice && !value && (
        <p className="text-xs text-diversity-red mt-1.5">Orders for that time just closed — switched back to ASAP.</p>
      )}
    </Card>
  );
}
