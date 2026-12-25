import { useState, type ReactNode } from "react";
import { Button, Card, Input, Badge, StatusChip, Sheet } from "../components/ui";
import type { OrderStatusValue } from "../components/ui";

const COLOR_SWATCHES: { name: string; token: string; value: string }[] = [
  { name: "Paper", token: "--color-paper", value: "var(--color-paper)" },
  { name: "Surface", token: "--color-surface", value: "var(--color-surface)" },
  { name: "Ink", token: "--color-ink", value: "var(--color-ink)" },
  { name: "Ticket", token: "--color-ticket", value: "var(--color-ticket)" },
  { name: "Signal", token: "--color-signal", value: "var(--color-signal)" },
  { name: "Sticker", token: "--color-sticker", value: "var(--color-sticker)" },
  { name: "OK", token: "--color-ok", value: "var(--color-ok)" },
  { name: "Wait", token: "--color-wait-fill", value: "var(--color-wait-fill)" },
  { name: "Bad", token: "--color-bad", value: "var(--color-bad)" },
];

const ALL_STATUSES: OrderStatusValue[] = ["placed", "confirmed", "out_for_delivery", "delivered", "refused", "cancelled", "expired"];

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mb-xl">
      <h2 className="text-label text-navy/50 mb-3">{title}</h2>
      {children}
    </section>
  );
}

export function DesignSystemDemo() {
  const [sheetOpen, setSheetOpen] = useState(false);

  return (
    <div className="min-h-screen bg-light-grey">
      <div className="mx-auto max-w-2xl px-page py-lg">
        <p className="text-label text-signal-ink mb-1">Design system</p>
        <h1 className="text-display text-ink mb-1">Kitchen Ticket</h1>
        <p className="text-body text-navy/60 mb-xl">
          The student app's tokens and shared UI primitives, in isolation (see CLAUDE.md →
          "Design system").
        </p>

        <Section title="Typography">
          <Card>
            <div className="space-y-3">
              <div>
                <p className="text-display text-navy">Order #A1B2C3</p>
                <p className="text-label text-navy/40">Display — order number, confirmation</p>
              </div>
              <div>
                <p className="text-title text-navy">Where should we drop off?</p>
                <p className="text-label text-navy/40">Title — screen headers</p>
              </div>
              <div>
                <p className="text-body text-navy">1&times; Chicken Doner, extra fries on the side.</p>
                <p className="text-label text-navy/40">Body — default text</p>
              </div>
              <div>
                <p className="text-label text-navy">Deliver to</p>
                <p className="text-label text-navy/40">Label — uppercase, tracked</p>
              </div>
              <div>
                <p className="text-price text-navy">&euro;6.50</p>
                <p className="text-label text-navy/40">Price — tabular-nums</p>
              </div>
              <div>
                <p className="text-status text-healthy-green">Confirmed</p>
                <p className="text-label text-navy/40">Status — small, bold, semantic-colored</p>
              </div>
            </div>
          </Card>
        </Section>

        <Section title="Color tokens">
          <div className="grid grid-cols-4 gap-3">
            {COLOR_SWATCHES.map((swatch) => (
              <div key={swatch.name} className="text-center">
                <div
                  className="h-14 w-full rounded-card mb-1.5 border border-navy/10"
                  style={{ backgroundColor: swatch.value }}
                />
                <p className="text-label text-navy leading-tight">{swatch.name}</p>
                <p className="text-[10px] text-navy/40 leading-tight">{swatch.token}</p>
              </div>
            ))}
          </div>
        </Section>

        <Section title="Buttons — Mobility Blue reserved for primary only">
          <Card>
            <div className="space-y-3">
              <Button variant="primary" fullWidth>
                Continue to service fee payment
              </Button>
              <Button variant="secondary" fullWidth>
                Not you? Use a different number
              </Button>
              <div className="flex gap-3">
                <Button variant="primary">Accept</Button>
                <Button variant="secondary">Cancel</Button>
                <Button variant="primary" disabled>
                  Disabled
                </Button>
              </div>
            </div>
          </Card>
        </Section>

        <Section title="Card — real elevation, not border-only">
          <Card>
            <p className="text-title text-navy mb-1">Campus Kebab House</p>
            <p className="text-body text-navy/60">Chicken Doner &middot; Falafel Wrap &middot; Fries</p>
          </Card>
        </Section>

        <Section title="Input — smaller radius than Button, Navy focus ring">
          <Card>
            <Input placeholder="+4915123456789" />
          </Card>
        </Section>

        <Section title="Status chips — parametrized by the 4 real order states">
          <Card>
            <div className="flex flex-wrap gap-2">
              {ALL_STATUSES.map((status) => (
                <StatusChip key={status} status={status} />
              ))}
            </div>
            <p className="text-label text-navy/40 mt-3">
              Generic Badge primitive underneath, for non-order-status pill use:
            </p>
            <div className="mt-1.5">
              <Badge color="var(--color-mobility-blue)">Live</Badge>
            </div>
          </Card>
        </Section>

        <Section title="Sheet — real bottom sheet, slide-up + drag handle">
          <Card>
            <Button variant="primary" onClick={() => setSheetOpen(true)}>
              Open sheet
            </Button>
          </Card>
        </Section>
      </div>

      <Sheet open={sheetOpen} onClose={() => setSheetOpen(false)} title="Start a new cart?">
        <p className="text-body text-navy/70 mb-4">
          Your cart has items from Campus Kebab House. Adding from Bremen Pizza Co. will clear it.
        </p>
        <div className="flex gap-2">
          <Button variant="secondary" fullWidth onClick={() => setSheetOpen(false)}>
            Cancel
          </Button>
          <Button variant="primary" fullWidth onClick={() => setSheetOpen(false)}>
            Start new cart
          </Button>
        </div>
      </Sheet>
    </div>
  );
}
