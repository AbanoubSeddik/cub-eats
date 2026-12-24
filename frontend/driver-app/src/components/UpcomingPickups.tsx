import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { UpcomingPickup } from "../lib/types";
import { Card } from "./ui";

const clockFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Berlin", hour: "2-digit", minute: "2-digit" });

/** "Coming up": orders the restaurant already put in this driver's zone,
 *  with the kitchen's ready time, so the driver knows when to come. Refetched
 *  whenever `version` bumps (WS: assignment / ready-time change / dispatch)
 *  and once a minute for the countdown. Nothing here starts GPS sharing —
 *  that stays tied to dispatched (out_for_delivery) orders only. */
export function UpcomingPickups({ token, version }: { token: string; version: number }) {
  const [pickups, setPickups] = useState<UpcomingPickup[]>([]);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    let cancelled = false;
    api
      .listUpcoming(token)
      .then((rows) => !cancelled && setPickups(rows))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [token, version]);

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(id);
  }, []);

  if (pickups.length === 0) return null;

  return (
    <section className="mb-6" aria-labelledby="upcoming-title">
      <h2 id="upcoming-title" className="text-title text-navy mb-2">
        Coming up
      </h2>
      <div className="space-y-2">
        {pickups.map((p) => {
          const minutes = p.ready_at ? Math.round((new Date(p.ready_at).getTime() - now) / 60000) : null;
          const where = p.drop_point
            ? `${p.drop_point.college_name}${p.drop_point.block_label ? ` — Block ${p.drop_point.block_label}` : ""}`
            : (p.custom_address ?? "Custom location");
          return (
            <Card key={p.id} className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-base font-bold text-navy">Order #{p.order_number}</p>
                <p className="text-sm text-navy/60 truncate">
                  {where} · {p.item_count} {p.item_count === 1 ? "item" : "items"}
                  {p.scheduled_for && ` · Slot ${clockFmt.format(new Date(p.scheduled_for))}`}
                </p>
              </div>
              {p.ready_at && (
                <div className="text-end shrink-0" data-testid="pickup-ready">
                  <p className="text-lg font-bold text-navy tabular-nums">Ready {clockFmt.format(new Date(p.ready_at))}</p>
                  <p className="text-xs text-navy/60">{minutes !== null && minutes > 0 ? `in ${minutes} min` : "ready now"}</p>
                </div>
              )}
            </Card>
          );
        })}
      </div>
    </section>
  );
}
