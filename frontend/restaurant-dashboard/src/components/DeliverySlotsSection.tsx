import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { DeliverySlot } from "../lib/types";
import { Button, Card, Input, Switch } from "./ui";

const DEFAULT_CUTOFF_MINUTES = 30;

// Manage-tab section for recurring daily delivery slots (see the backend's
// DeliverySlot). Self-contained — owns its own fetch/state — so it drops
// into ManageScreen as one line, rather than threading another resource's
// state through that already-long screen. Inline add form + per-row
// active toggle/remove, same interaction shape as the driver roster.
export function DeliverySlotsSection({ token }: { token: string }) {
  const { t } = useTranslation();
  const [slots, setSlots] = useState<DeliverySlot[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [time, setTime] = useState("19:00");
  const [cutoff, setCutoff] = useState(String(DEFAULT_CUTOFF_MINUTES));
  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);

  useEffect(() => {
    api
      .listSlots(token)
      .then(setSlots)
      .catch((err) => setError(err instanceof ApiError ? err.detail : t("slots.loadError")));
  }, [token]);

  const sortByTime = (list: DeliverySlot[]) => [...list].sort((a, b) => a.time.localeCompare(b.time));

  const create = async () => {
    setSaving(true);
    setError(null);
    try {
      const slot = await api.createSlot(token, { time, cutoff_minutes: Number(cutoff) || 0 });
      setSlots((prev) => sortByTime([...prev, slot]));
      setAdding(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("slots.saveError"));
    } finally {
      setSaving(false);
    }
  };

  const toggle = async (slot: DeliverySlot) => {
    setBusyId(slot.id);
    setError(null);
    try {
      const updated = await api.updateSlot(token, slot.id, { is_active: !slot.is_active });
      setSlots((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("slots.saveError"));
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (slot: DeliverySlot) => {
    setBusyId(slot.id);
    setError(null);
    try {
      await api.deleteSlot(token, slot.id);
      setSlots((prev) => prev.filter((s) => s.id !== slot.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("slots.removeError"));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <Card>
      <div className="flex items-center justify-between mb-1">
        <h2 className="text-label text-navy/50">{t("slots.title")}</h2>
        {!adding && (
          <button onClick={() => setAdding(true)} className="text-sm font-medium text-mobility-blue">
            {t("slots.add")}
          </button>
        )}
      </div>
      <p className="text-xs text-navy/40 mb-3">{t("slots.hint", { cutoff: DEFAULT_CUTOFF_MINUTES })}</p>

      {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

      {adding && (
        <div className="flex flex-wrap items-end gap-3 mb-3">
          <label className="text-sm text-navy/70">
            {t("slots.time")}
            <Input type="time" value={time} onChange={(e) => setTime(e.target.value)} className="mt-1 w-36" />
          </label>
          <label className="text-sm text-navy/70">
            {t("slots.cutoff")}
            <Input type="number" min={0} max={720} value={cutoff} onChange={(e) => setCutoff(e.target.value)} className="mt-1 w-36" />
          </label>
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => setAdding(false)} disabled={saving}>
              {t("common.cancel")}
            </Button>
            <Button variant="primary" onClick={create} disabled={saving || !time}>
              {saving ? t("common.saving") : t("common.save")}
            </Button>
          </div>
        </div>
      )}

      {slots.length === 0 && !error && !adding && <p className="text-sm text-navy/40 py-4 text-center">{t("slots.noSlots")}</p>}

      <ul className="divide-y divide-navy/10">
        {slots.map((slot) => (
          <li key={slot.id} className={`flex items-center justify-between gap-3 py-2 ${slot.is_active ? "" : "opacity-60"}`}>
            <div>
              <p className="text-base font-semibold text-navy tabular-nums">{slot.time}</p>
              <p className="text-xs text-navy/50">{t("slots.cutoffLabel", { minutes: slot.cutoff_minutes })}</p>
            </div>
            <div className="flex items-center gap-4">
              <Switch
                checked={slot.is_active}
                onChange={() => toggle(slot)}
                disabled={busyId === slot.id}
                label={t("slots.activeLabel", { time: slot.time })}
              />
              <button onClick={() => remove(slot)} disabled={busyId === slot.id} className="text-sm font-medium text-diversity-red">
                {t("common.remove")}
              </button>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}
