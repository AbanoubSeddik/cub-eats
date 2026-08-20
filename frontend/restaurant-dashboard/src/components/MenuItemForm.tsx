import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { MenuItem } from "../lib/types";
import { Button, Card, Input } from "./ui";

interface Props {
  token: string;
  item?: MenuItem; // undefined = create mode
  onSaved: (item: MenuItem) => void;
  onCancel: () => void;
}

export function MenuItemForm({ token, item, onSaved, onCancel }: Props) {
  const { t } = useTranslation();
  const [name, setName] = useState(item?.name ?? "");
  const [price, setPrice] = useState(item?.price ?? "");
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const valid = name.trim().length > 0 && /^\d+(\.\d{1,2})?$/.test(price.trim());

  const save = async () => {
    if (!valid) return;
    setSaving(true);
    setError(null);
    try {
      const saved = item
        ? await api.updateMenuItem(token, item.id, { name: name.trim(), price: price.trim(), image: imageFile ?? undefined })
        : await api.createMenuItem(token, { name: name.trim(), price: price.trim(), image: imageFile ?? undefined });
      onSaved(saved);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("menuItemForm.saveError"));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card className="mb-3">
      <h3 className="text-label text-navy/50 mb-2">{item ? t("menuItemForm.editTitle") : t("menuItemForm.newTitle")}</h3>
      <Input placeholder={t("menuItemForm.namePlaceholder")} value={name} onChange={(e) => setName(e.target.value)} className="mb-2" />
      <Input
        placeholder={t("menuItemForm.pricePlaceholder")}
        value={price}
        onChange={(e) => setPrice(e.target.value)}
        inputMode="decimal"
        className="mb-2"
      />
      {/* file:me-3, not file:mr-3 — the ::file-selector-button sits before
          the "no file chosen" text, and needs its trailing margin to flip
          to the start side under RTL the same way everything else here
          does. */}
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
