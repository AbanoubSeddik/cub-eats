import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Bundle, MenuItem } from "../lib/types";
import { toDatetimeLocal } from "../lib/schedule";
import { Button, Card, Input } from "./ui";

interface Props {
  token: string;
  menuItems: MenuItem[];
  bundle?: Bundle; // undefined = create mode
  onSaved: (bundle: Bundle) => void;
  onCancel: () => void;
}

export function BundleForm({ token, menuItems, bundle, onSaved, onCancel }: Props) {
  const { t } = useTranslation();
  const [name, setName] = useState(bundle?.name ?? "");
  const [price, setPrice] = useState(bundle?.price ?? "");
  const [imageFile, setImageFile] = useState<File | null>(null);
  // menu_item_id -> quantity, 0/absent means "not in this bundle".
  const [quantities, setQuantities] = useState<Record<number, number>>(() =>
    Object.fromEntries((bundle?.items ?? []).map((item) => [item.menu_item_id, item.quantity])),
  );
  // Both-or-neither, same shape as DealForm's own starts_at/ends_at — see
  // the backend's models.Bundle docstring. Empty string here means "no
  // window" throughout this form, converted to real ISO/null only at save
  // time.
  const [startsAt, setStartsAt] = useState(bundle?.starts_at ? toDatetimeLocal(bundle.starts_at) : "");
  const [endsAt, setEndsAt] = useState(bundle?.ends_at ? toDatetimeLocal(bundle.ends_at) : "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const setQuantity = (menuItemId: number, quantity: number) => {
    setQuantities((prev) => {
      const next = { ...prev };
      if (quantity <= 0) delete next[menuItemId];
      else next[menuItemId] = quantity;
      return next;
    });
  };

  const items = Object.entries(quantities).map(([menuItemId, quantity]) => ({ menu_item_id: Number(menuItemId), quantity }));
  // Same both-or-neither check the backend enforces (validate()) —
  // immediate client-side feedback, never the actual authority (the
  // server re-checks regardless, same posture as every other validated
  // field in this app).
  const scheduleValid = !!startsAt === !!endsAt;
  const valid = name.trim().length > 0 && /^\d+(\.\d{1,2})?$/.test(price.trim()) && items.length > 0 && scheduleValid;

  const save = async () => {
    if (!valid) return;
    setSaving(true);
    setError(null);
    try {
      const base = { name: name.trim(), price: price.trim(), items, image: imageFile ?? undefined };
      const saved = bundle
        ? await api.updateBundle(token, bundle.id, {
            ...base,
            // Explicit null clears an existing window when the restaurant
            // emptied both fields on an edit — see api.ts's updateBundle
            // docs for why undefined vs null matters here.
            starts_at: startsAt ? new Date(startsAt).toISOString() : null,
            ends_at: endsAt ? new Date(endsAt).toISOString() : null,
          })
        : await api.createBundle(token, {
            ...base,
            starts_at: startsAt ? new Date(startsAt).toISOString() : undefined,
            ends_at: endsAt ? new Date(endsAt).toISOString() : undefined,
          });
      onSaved(saved);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("bundleForm.saveError"));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card className="mb-3">
      <h3 className="text-label text-navy/50 mb-2">{bundle ? t("bundleForm.editTitle") : t("bundleForm.newTitle")}</h3>
      <Input placeholder={t("bundleForm.namePlaceholder")} value={name} onChange={(e) => setName(e.target.value)} className="mb-2" />
      <Input
        placeholder={t("bundleForm.pricePlaceholder")}
        value={price}
        onChange={(e) => setPrice(e.target.value)}
        inputMode="decimal"
        className="mb-2"
      />

      <p className="text-xs text-navy/50 mb-1">{t("bundleForm.itemsLabel")}</p>
      {menuItems.length === 0 ? (
        <p className="text-sm text-navy/40 mb-2">{t("bundleForm.noMenuItems")}</p>
      ) : (
        <div className="max-h-48 overflow-y-auto mb-2 space-y-1.5 rounded-input border border-navy/10 p-2">
          {menuItems.map((item) => (
            <div key={item.id} className="flex items-center justify-between gap-2 text-sm">
              <span className="text-navy truncate">{item.name}</span>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => setQuantity(item.id, (quantities[item.id] ?? 0) - 1)}
                  className="h-6 w-6 rounded-full border border-navy/20 text-navy flex items-center justify-center"
                  aria-label={t("bundleForm.decrease", { name: item.name })}
                >
                  &minus;
                </button>
                <span className="w-4 text-center text-navy">{quantities[item.id] ?? 0}</span>
                <button
                  type="button"
                  onClick={() => setQuantity(item.id, (quantities[item.id] ?? 0) + 1)}
                  className="h-6 w-6 rounded-full border border-navy/20 text-navy flex items-center justify-center"
                  aria-label={t("bundleForm.increase", { name: item.name })}
                >
                  +
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Optional visibility window, both-or-neither — same datetime-local
          pair as DealForm's starts_at/ends_at inputs, just optional here
          (leaving both blank means no time limit at all). Clearing both on
          an existing bundle's edit removes its window entirely — see
          api.ts's updateBundle for how that clear signal is sent. */}
      <p className="text-xs text-navy/50 mb-1">{t("bundleForm.availabilityWindow")}</p>
      <label className="block text-xs text-navy/50 mb-1">{t("dealForm.starts")}</label>
      <input
        type="datetime-local"
        value={startsAt}
        onChange={(e) => setStartsAt(e.target.value)}
        className="w-full rounded-input border border-navy/15 px-3 py-2 text-sm text-navy mb-2"
      />
      <label className="block text-xs text-navy/50 mb-1">{t("dealForm.ends")}</label>
      <input
        type="datetime-local"
        value={endsAt}
        onChange={(e) => setEndsAt(e.target.value)}
        className="w-full rounded-input border border-navy/15 px-3 py-2 text-sm text-navy mb-2"
      />
      {!scheduleValid && <p className="text-xs text-diversity-red mb-2">{t("bundleForm.scheduleMismatch")}</p>}

      {/* file:me-3, not file:mr-3 — same RTL-mirroring reasoning as
          MenuItemForm's identical input. */}
      <input
        type="file"
        accept="image/*"
        onChange={(e) => setImageFile(e.target.files?.[0] ?? null)}
        className="mb-3 text-sm text-navy/70 file:me-3 file:rounded-full file:border-0 file:bg-navy/8 file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-navy"
      />
      {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}
      <div className="flex gap-2">
        <Button variant="secondary" onClick={onCancel} disabled={saving}>
          {t("common.cancel")}
        </Button>
        <Button onClick={save} disabled={saving || !valid}>
          {saving ? t("common.saving") : t("common.save")}
        </Button>
      </div>
    </Card>
  );
}
