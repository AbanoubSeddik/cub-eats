import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Driver } from "../lib/types";
import { Button, Card, Switch } from "./ui";

interface Props {
  token: string;
  driver: Driver;
  onEdit: () => void;
  onUpdated: (driver: Driver) => void;
  onRemoved: (id: number) => void;
}

export function DriverRow({ token, driver, onEdit, onUpdated, onRemoved }: Props) {
  const { t } = useTranslation();
  const [toggling, setToggling] = useState(false);
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggleActive = async () => {
    setToggling(true);
    setError(null);
    try {
      const updated = await api.updateDriver(token, driver.id, { is_active: !driver.is_active });
      onUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("driverRow.updateError"));
    } finally {
      setToggling(false);
    }
  };

  const remove = async () => {
    setRemoving(true);
    setError(null);
    try {
      await api.deleteDriver(token, driver.id);
      onRemoved(driver.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("driverRow.removeError"));
      setRemoving(false);
    }
  };

  // Same clipboard-with-visible-fallback pattern as the student app's
  // referral-code copy (ProfileScreen) — the token is already on screen,
  // so a denied clipboard permission just means the staff member copies it
  // by hand instead, not a broken feature.
  const copyToken = async () => {
    try {
      await navigator.clipboard.writeText(driver.token);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // clipboard permission denied — token is already visible below
    }
  };

  return (
    <Card className="flex flex-col gap-2">
      <div className="flex items-start justify-between gap-2">
        <p className="text-base font-medium text-navy">{driver.name}</p>
        <Switch checked={driver.is_active} onChange={toggleActive} disabled={toggling} label={t("driverRow.activeLabel", { name: driver.name })} />
      </div>

      {/* No driver app exists yet (Stage 3) — there's no real login link to
          hand out today, just the raw token. Once Stage 3 ships a driver
          login route this becomes a real magic-link URL; showing a fake
          URL now would point staff at a page that doesn't exist.
          NOTE (found while translating, not fixed — out of scope for this
          i18n pass): this copy is now stale — the driver app shipped in
          Stage 3 and a real magic-link URL exists (see CLAUDE.md's Driver
          flow section). Flagging rather than silently rewriting dashboard
          copy as a drive-by inside an i18n-only change. */}
      <div>
        <p className="text-xs text-navy/40 mb-1">{t("driverRow.tokenHint")}</p>
        <div className="flex items-center justify-between gap-2 rounded-input bg-navy/5 px-3 py-2">
          <code className="text-xs text-navy/70 truncate">{driver.token}</code>
          <button onClick={copyToken} className="text-xs font-medium text-mobility-blue shrink-0">
            {copied ? t("common.copied") : t("common.copy")}
          </button>
        </div>
      </div>

      {error && <p className="text-sm text-diversity-red">{error}</p>}

      {confirmingRemove ? (
        <div className="flex gap-2 mt-1">
          <Button variant="secondary" fullWidth onClick={() => setConfirmingRemove(false)} disabled={removing}>
            {t("common.cancel")}
          </Button>
          <Button variant="danger" fullWidth onClick={remove} disabled={removing}>
            {removing ? t("common.removing") : t("common.confirmRemove")}
          </Button>
        </div>
      ) : (
        <div className="flex gap-3 mt-1">
          <button onClick={onEdit} className="text-sm font-medium text-mobility-blue">
            {t("common.edit")}
          </button>
          <button onClick={() => setConfirmingRemove(true)} className="text-sm font-medium text-diversity-red">
            {t("common.remove")}
          </button>
        </div>
      )}
    </Card>
  );
}
