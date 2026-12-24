import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Button, Card, Input } from "./ui";

// Missed-order SMS escalation settings (Manage tab) — the restaurant's own
// alert phone. Only ever reads/writes the authenticated restaurant (the
// endpoint has no id in its URL; see DashboardAlertSettingsView). Blank =
// SMS escalation off; the in-dashboard alarm works either way.
export function AlertPhoneCard() {
  const { auth } = useAuth();
  const { t } = useTranslation();
  const [saved, setSaved] = useState<string | null>(null);
  const [value, setValue] = useState("");
  const [smsMinutes, setSmsMinutes] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [justSaved, setJustSaved] = useState(false);

  useEffect(() => {
    if (!auth) return;
    api
      .getAlertSettings(auth.token)
      .then((s) => {
        setSaved(s.alert_phone);
        setValue(s.alert_phone);
        setSmsMinutes(Math.max(1, Math.round(s.escalation_sms_seconds / 60)));
      })
      .catch(() => setError(t("alertPhone.loadError")));
  }, [auth, t]);

  if (!auth) return null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setJustSaved(false);
    setSaving(true);
    try {
      const s = await api.updateAlertPhone(auth.token, value.trim());
      setSaved(s.alert_phone);
      setValue(s.alert_phone);
      setJustSaved(true);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 400 ? t("alertPhone.invalid") : t("alertPhone.saveError"));
    } finally {
      setSaving(false);
    }
  };

  const dirty = saved !== null && value.trim() !== saved;

  return (
    <Card>
      <h2 className="text-label text-navy/50 mb-1">{t("alertPhone.title")}</h2>
      <p className="text-sm text-navy/60 mb-3">
        {smsMinutes !== null ? t("alertPhone.description", { count: smsMinutes }) : t("alertPhone.descriptionGeneric")}
      </p>
      <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
        {/* dir="ltr" on the input itself: a phone number is always LTR,
            even inside the Arabic (RTL) layout around it. */}
        <Input
          type="tel"
          dir="ltr"
          inputMode="tel"
          autoComplete="tel"
          value={value}
          onChange={(e) => {
            setValue(e.target.value);
            setJustSaved(false);
          }}
          placeholder="+4915123456789"
          aria-label={t("alertPhone.title")}
          className="max-w-[18rem]"
        />
        <Button variant="secondary" type="submit" disabled={saving || !dirty}>
          {saving ? t("common.saving") : t("common.save")}
        </Button>
      </form>
      {error && <p className="text-sm text-diversity-red mt-2">{error}</p>}
      {!error && justSaved && (
        <p className="text-sm text-navy/60 mt-2">{saved ? t("alertPhone.savedOn") : t("alertPhone.savedOff")}</p>
      )}
      {!error && !justSaved && saved === "" && <p className="text-sm text-navy/40 mt-2">{t("alertPhone.currentlyOff")}</p>}
    </Card>
  );
}
