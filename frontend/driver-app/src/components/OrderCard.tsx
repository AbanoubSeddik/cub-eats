import { useState } from "react";
import { api, ApiError } from "../lib/api";
import type { Order } from "../lib/types";
import { Button, Card } from "./ui";

export function OrderCard({ token, order, onDelivered }: { token: string; order: Order; onDelivered: (orderId: number) => void }) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const markDelivered = async () => {
    setLoading(true);
    setError(null);
    try {
      await api.markDelivered(token, order.id);
      onDelivered(order.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't mark this delivered. Try again.");
      setLoading(false);
    }
  };

  // order.drop_point is null for a custom (geocoded, off the fixed college
  // list) drop-off — see CLAUDE.md's "Custom student location" section.
  // Falls back to a plain Navy accent + the address instead of a
  // college/block; real per-order styling for a custom pin is Stage 2's job.
  const blockLabel = order.drop_point?.block_label ?? null;
  const accent = order.drop_point?.college_primary_color ?? "#00204d";
  const locationLabel = order.drop_point ? order.drop_point.college_name : (order.custom_address ?? "Custom location");

  // Either sellable location already resolves to a lat/lng — a fixed
  // college drop point (DriverDropPointSerializer now exposes lat/lng
  // alongside the college fields) or a custom student-pinned location
  // (custom_lat/custom_lng — see CLAUDE.md's "Custom student location"
  // section) — so this needs no branching beyond picking whichever the
  // order actually has. Plain deep link, not the Maps JS API/SDK: no API
  // key or billing account, same "avoid a paid mapping service unless
  // genuinely needed" posture as this app's Leaflet/OSM choice elsewhere.
  const destinationLat = order.drop_point?.lat ?? order.custom_lat;
  const destinationLng = order.drop_point?.lng ?? order.custom_lng;
  const mapsUrl =
    destinationLat && destinationLng
      ? `https://www.google.com/maps/dir/?api=1&destination=${destinationLat},${destinationLng}`
      : null;

  return (
    <Card padded={false} className="flex overflow-hidden">
      {/* Block letter — per CLAUDE.md's Driver flow Stage 3, "the single
          most important piece of information" on the card, so it's the
          biggest thing here by a wide margin, not just a corner label.
          "•" for single-point colleges (no block to show) rather than
          leaving the space blank. */}
      <div
        className="flex items-center justify-center w-24 shrink-0 text-white text-display font-black text-4xl"
        style={{ backgroundColor: accent }}
        aria-hidden={blockLabel === null}
      >
        {blockLabel ?? "•"}
      </div>

      <div className="flex-1 p-4 flex flex-col gap-3 min-w-0">
        <div>
          <p className="text-lg font-bold text-navy">Order #{order.order_number}</p>
          {/* The student chose this delivery time — they'll be expecting
              the driver around then, not "as soon as possible". */}
          {order.group && (
            <p className="mt-0.5 mr-1 inline-block rounded-md bg-navy/10 px-2 py-0.5 text-sm font-semibold text-navy">
              Group · {order.group.member_count} people
            </p>
          )}
          {order.scheduled_for && (
            <p className="mt-0.5 inline-block rounded-md bg-navy px-2 py-0.5 text-sm font-semibold text-white">
              Slot {formatSlotTime(order.scheduled_for)}
            </p>
          )}
          <p className="text-sm text-navy/60">
            {locationLabel}
            {blockLabel ? ` — Block ${blockLabel}` : ""}
          </p>
          {/* Null for a student who hasn't set a name yet — see the
              backend's Student.name docstring. Silently omitted rather
              than a placeholder line, same graceful-degradation posture
              as the restaurant dashboard's own treatment. */}
          {order.student_name && <p className="text-sm text-navy/60 font-medium">{order.student_name}</p>}
        </div>

        <ul className="text-sm text-navy/70 space-y-0.5">
          {order.items.map((item, i) => (
            <li key={i}>
              {item.quantity}&times; {item.name}
              {item.contributor_name && <span className="font-medium text-navy/50"> · for {item.contributor_name}</span>}
              {item.notes && <span className="italic text-navy/50"> ({item.notes})</span>}
            </li>
          ))}
        </ul>

        <PaymentLine order={order} />

        {error && <p className="text-sm text-diversity-red">{error}</p>}

        {/* Delivered — the primary action on this card — gets its own
            full-width row rather than sharing one with the icon buttons.
            Real overflow caught live while adding the Maps button: three
            items crammed into one row left "Delivered" too narrow for its
            own text to fit (a flex item's automatic min-width is its
            content's natural unwrapped size, so a shared row either
            overflowed the card or squeezed the text down to illegible).
            Stacking instead sidesteps that fragility entirely regardless of
            screen width, and gives the actual primary action more visual
            weight than being squeezed alongside two secondary icons ever
            did. Call/Maps get an explicit h-16 now that they're not in a
            row with items-stretch to size them off of. */}
        <div className="mt-auto flex flex-col gap-2">
          <div className="flex gap-2">
            {/* Hand-styled to match Button's visual output rather than
                reusing the component directly — tel: needs a real <a>, and
                Button only renders a <button>. Icon-only now (was a text
                "Call" pill) — Healthy Green here is a deliberate one-off
                exception to CLAUDE.md's "Healthy Green reserved for
                confirmed/out_for_delivery/delivered" rule: green-for-call is
                its own universal, unrelated convention, not an order-status
                signal, so it doesn't actually collide with what that rule is
                protecting against. */}
            <a
              href={`tel:${order.student_phone_number}`}
              aria-label={`Call ${order.student_phone_number}`}
              className="inline-flex items-center justify-center shrink-0 w-16 h-16 rounded-full bg-healthy-green text-white"
            >
              <svg viewBox="0 0 24 24" fill="currentColor" className="w-7 h-7" aria-hidden="true">
                <path d="M6.62 10.79a15.05 15.05 0 0 0 6.59 6.59l2.2-2.2a1 1 0 0 1 1.02-.24c1.12.37 2.33.57 3.57.57a1 1 0 0 1 1 1V20a1 1 0 0 1-1 1C10.61 21 3 13.39 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.24.2 2.45.57 3.57a1 1 0 0 1-.25 1.02l-2.2 2.2z" />
              </svg>
            </a>
            {/* Plain https://www.google.com/maps/dir/?api=1&destination=...
                deep link — not the Maps JS API/SDK, so no API key or billing
                account. Prompts to open the native Google Maps app on mobile
                if installed, otherwise falls back to Maps in the browser.
                target="_blank" so handing off to that app/tab never unloads
                this one. Navy (not Mobility Blue, which CLAUDE.md reserves
                for this screen's genuinely-in-motion live-tracking accents,
                not a static action button, and not the primary CTA here —
                Delivered is) — same "secondary action, not a status color"
                posture as the Call button's own deliberate green-for-call
                exception. */}
            {mapsUrl && (
              <a
                href={mapsUrl}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={`Open directions to ${locationLabel}`}
                className="inline-flex items-center justify-center shrink-0 w-16 h-16 rounded-full bg-navy text-white"
              >
                <svg viewBox="0 0 24 24" fill="currentColor" className="w-7 h-7" aria-hidden="true">
                  <path d="M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7zm0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5z" />
                </svg>
              </a>
            )}
          </div>
          <Button variant="success" fullWidth onClick={markDelivered} disabled={loading}>
            {loading ? "…" : "Delivered"}
          </Button>
        </div>
      </div>
    </Card>
  );
}

// Europe/Berlin wall-clock — slots are defined in local campus time (see
// the backend's DeliverySlot), not the phone's own timezone.
function formatSlotTime(iso: string): string {
  return new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Berlin", hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
}

// What the driver does about money at the door — the one thing on this
// card a mistake here costs real money for (charging a student twice, or
// handing over food unpaid).
// Colour calls (CLAUDE.md colour rules): PAID is Navy-solid, not Healthy
// Green (reserved for order states). A failed online payment is Diversity
// Red: it needs destructive-level attention, because the driver must
// collect money they'd otherwise assume was already paid.
function PaymentLine({ order }: { order: Order }) {
  if (order.payment_method === "online" && (order.payment_status === "capture_failed" || order.payment_status === "capture_review")) {
    return (
      <p role="alert" className="rounded-xl bg-diversity-red px-3 py-2 text-base font-bold text-white">
        Payment failed — collect €{order.amount_to_collect}
      </p>
    );
  }
  if (order.payment_method === "online") {
    return (
      <p className="rounded-xl bg-navy px-3 py-2 text-base text-white">
        <span className="font-extrabold tracking-wide">PAID</span>
        <span className="font-medium"> — don't collect money</span>
      </p>
    );
  }
  return (
    <p className="text-sm text-navy/60">
      <span className="font-semibold">{order.payment_method === "cash" ? "Cash" : "Card"}</span>
      <span> · Collect </span>
      <span className="font-semibold text-navy tabular-nums">€{order.amount_to_collect}</span>
    </p>
  );
}
