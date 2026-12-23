import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Deal, DiscountType } from "../lib/types";
import { toDatetimeLocal } from "../lib/schedule";
import { Button, Card, Input } from "./ui";

interface Props {
  token: string;
  deal?: Deal; // undefined = create mode
  onSaved: (deal: Deal) => void;
  onCancel: () => void;
}

export function DealForm({ token, deal, onSaved, onCancel }: Props) {
  const { t } = useTranslation();
  const [title, setTitle] = useState(deal?.title ?? "");
  const [discountType, setDiscountType] = useState<DiscountType>(deal?.discount_type ?? "percentage");
  const [discountValue, setDiscountValue] = useState(deal?.discount_value ?? "");
  const [startsAt, setStartsAt] = useState(deal ? toDatetimeLocal(deal.starts_at) : "");
  const [endsAt, setEndsAt] = useState(deal ? toDatetimeLocal(deal.ends_at) : "");
  // Only offered on create — announcing an edit to an already-live deal
  // isn't "a new deal", and keeps this optional feature's scope minimal.
  const [announce, setAnnounce] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const valid = title.trim().length > 0 && discountValue.trim().length > 0 && !!startsAt && !!endsAt;

  const save = async () => {
    if (!valid) return;
    setSaving(true);
    setError(null);
    try {
      const payload = {
        title: title.trim(),
        discount_type: discountType,
        discount_value: discountValue.trim(),
        starts_at: new Date(startsAt).toISOString(),
        ends_at: new Date(endsAt).toISOString(),
      };
      const saved = deal ? await api.updateDeal(token, deal.id, payload) : await api.createDeal(token, { ...payload, announce });
      // The backend caps announcement pushes per restaurant per 24h
      // (security hardening M7). The deal is still saved; tell staff the
      // push didn't go out rather than letting them assume it did. A plain
      // alert because this form unmounts on save — kept deliberately
      // minimal instead of threading a notice through ManageScreen.
      const result = saved as Deal & { announcement_skipped?: boolean; announcement_limit_per_day?: number };
      if (result.announcement_skipped) {
        window.alert(t("dealForm.announceSkipped", { n: result.announcement_limit_per_day ?? 2 }));
      }
      onSaved(saved);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("dealForm.saveError"));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card className="mb-3">
      <h3 className="text-label text-navy/50 mb-2">{deal ? t("dealForm.editTitle") : t("dealForm.newTitle")}</h3>
      <Input placeholder={t("dealForm.titlePlaceholder")} value={title} onChange={(e) => setTitle(e.target.value)} className="mb-2" />

      <div className="flex gap-2 mb-2">
        <select
          value={discountType}
          onChange={(e) => setDiscountType(e.target.value as DiscountType)}
          className="rounded-input border border-navy/15 px-3 py-2 text-sm text-navy bg-white"
        >
          <option value="percentage">{t("dealForm.percentOff")}</option>
          <option value="flat">{t("dealForm.amountOff")}</option>
        </select>
        <Input
          placeholder={discountType === "percentage" ? t("dealForm.percentPlaceholder") : t("dealForm.amountPlaceholder")}
          value={discountValue}
          onChange={(e) => setDiscountValue(e.target.value)}
          inputMode="decimal"
          className="flex-1"
        />
      </div>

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
        className="w-full rounded-input border border-navy/15 px-3 py-2 text-sm text-navy mb-3"
      />

      {!deal && (
        <label className="flex items-center gap-2 mb-3 text-sm text-navy/70">
          <input type="checkbox" checked={announce} onChange={(e) => setAnnounce(e.target.checked)} />
          {t("dealForm.announce")}
        </label>
      )}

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
