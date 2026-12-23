import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { PREP_CHOICES, setRestaurantDefaultPrep } from "../lib/prepTime";
import { Card } from "./ui";

// Manage tab: the restaurant's default prep time — the button pre-selected
// when accepting on a device that hasn't picked one yet (a device's own
// last choice wins). Only ever the authenticated restaurant (no id in the
// endpoint URL). One tap saves; no separate Save button.
export function PrepTimeCard() {
  const { auth } = useAuth();
  const { t } = useTranslation();
  const [value, setValue] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [justSaved, setJustSaved] = useState(false);

  useEffect(() => {
    if (!auth) return;
    api
      .getPrepSettings(auth.token)
      .then((s) => setValue(s.default_prep_minutes))
      .catch(() => setError(t("prep.loadError")));
  }, [auth, t]);

  if (!auth) return null;

  const choose = async (minutes: number) => {
    setError(null);
    setJustSaved(false);
    setSaving(true);
    try {
      const s = await api.updatePrepSettings(auth.token, minutes);
      setValue(s.default_prep_minutes);
      setRestaurantDefaultPrep(auth.token, s.default_prep_minutes);
      setJustSaved(true);
    } catch {
      setError(t("prep.saveError"));
    } finally {
      setSaving(false);
    }
  };

  const choices: number[] = value !== null && !PREP_CHOICES.includes(value as (typeof PREP_CHOICES)[number])
    ? [...PREP_CHOICES, value].sort((a, b) => a - b)
    : [...PREP_CHOICES];

  return (
    <Card>
      <h2 className="text-label text-navy/50 mb-1">{t("prep.settingsTitle")}</h2>
      <p className="text-sm text-navy/60 mb-3">{t("prep.settingsDescription")}</p>
      <div role="radiogroup" aria-label={t("prep.settingsTitle")} className="flex flex-wrap gap-2">
        {choices.map((minutes) => {
          const selected = minutes === value;
          return (
            <button
              key={minutes}
              type="button"
              role="radio"
              aria-checked={selected}
              disabled={saving || value === null}
              onClick={() => choose(minutes)}
              // A setting, not a CTA: Navy-solid selection like the other
              // segmented choices (not Mobility Blue).
              className={`min-h-10 min-w-16 rounded-full px-3 text-sm font-semibold tabular-nums disabled:opacity-40 ${
                selected ? "bg-navy text-white" : "border border-navy/25 text-navy hover:bg-navy/5"
              }`}
            >
              {t("prep.minutes", { n: minutes })}
            </button>
          );
        })}
      </div>
      {justSaved && <p className="text-sm text-navy/60 mt-2" role="status">{t("prep.saved")}</p>}
      {error && <p className="text-sm text-diversity-red mt-2">{error}</p>}
    </Card>
  );
}
