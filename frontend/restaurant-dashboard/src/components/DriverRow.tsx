import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Driver, DriverWithLink } from "../lib/types";
import { Button, Card, Switch } from "./ui";

interface Props {
  token: string;
  driver: Driver;
  onEdit: () => void;
  onUpdated: (driver: Driver) => void;
  onRemoved: (id: number) => void;
  /** A fresh login link was issued — the parent shows it once. */
  onLinkIssued: (driver: DriverWithLink) => void;
}

export function DriverRow({ token, driver, onEdit, onUpdated, onRemoved, onLinkIssued }: Props) {
  const { t } = useTranslation();
  const [toggling, setToggling] = useState(false);
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [confirmingRegenerate, setConfirmingRegenerate] = useState(false);
  const [regenerating, setRegenerating] = useState(false);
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

  // Driver tokens are stored hashed server-side, so an existing link can
  // never be shown again — the only way to (re)share one is to issue a new
  // link, which kills the old one and logs the driver's open app out.
  const regenerate = async () => {
    setRegenerating(true);
    setError(null);
    try {
      const issued = await api.regenerateDriverLink(token, driver.id);
      setConfirmingRegenerate(false);
      onLinkIssued(issued);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("driverRow.regenerateError"));
    } finally {
      setRegenerating(false);
    }
  };

  return (
    <Card className="flex flex-col gap-2">
      <div className="flex items-start justify-between gap-2">
        <p className="text-base font-medium text-navy">{driver.name}</p>
        <Switch checked={driver.is_active} onChange={toggleActive} disabled={toggling} label={t("driverRow.activeLabel", { name: driver.name })} />
      </div>

      <p className="text-xs text-navy/40">{t("driverRow.linkHint")}</p>

      {error && <p className="text-sm text-diversity-red">{error}</p>}

      {confirmingRegenerate ? (
        <div className="mt-1">
          <p className="text-sm text-navy/70 mb-2">{t("driverRow.confirmRegenerate", { name: driver.name })}</p>
          <div className="flex gap-2">
            <Button variant="secondary" fullWidth onClick={() => setConfirmingRegenerate(false)} disabled={regenerating}>
              {t("common.cancel")}
            </Button>
            <Button fullWidth onClick={regenerate} disabled={regenerating}>
              {regenerating ? t("driverRow.regenerating") : t("driverRow.confirmRegenerateButton")}
            </Button>
          </div>
        </div>
      ) : confirmingRemove ? (
        <div className="flex gap-2 mt-1">
          <Button variant="secondary" fullWidth onClick={() => setConfirmingRemove(false)} disabled={removing}>
            {t("common.cancel")}
          </Button>
          <Button variant="danger" fullWidth onClick={remove} disabled={removing}>
            {removing ? t("common.removing") : t("common.confirmRemove")}
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap gap-x-3 gap-y-1 mt-1">
          <button onClick={onEdit} className="text-sm font-medium text-mobility-blue">
            {t("common.edit")}
          </button>
          <button onClick={() => setConfirmingRegenerate(true)} className="text-sm font-medium text-mobility-blue">
            {t("driverRow.regenerateLink")}
          </button>
          <button onClick={() => setConfirmingRemove(true)} className="text-sm font-medium text-diversity-red">
            {t("common.remove")}
          </button>
        </div>
      )}
    </Card>
  );
}
