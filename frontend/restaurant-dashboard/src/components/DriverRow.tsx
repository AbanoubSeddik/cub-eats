import { useState } from "react";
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
      setError(err instanceof ApiError ? err.detail : "Couldn't update this driver. Try again.");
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
      setError(err instanceof ApiError ? err.detail : "Couldn't remove this driver. Try again.");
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
        <Switch checked={driver.is_active} onChange={toggleActive} disabled={toggling} label={`${driver.name} active`} />
      </div>

      {/* No driver app exists yet (Stage 3) — there's no real login link to
          hand out today, just the raw token. Once Stage 3 ships a driver
          login route this becomes a real magic-link URL; showing a fake
          URL now would point staff at a page that doesn't exist. */}
      <div>
        <p className="text-xs text-navy/40 mb-1">Driver token — send via WhatsApp/text (no driver app yet)</p>
        <div className="flex items-center justify-between gap-2 rounded-input bg-navy/5 px-3 py-2">
          <code className="text-xs text-navy/70 truncate">{driver.token}</code>
          <button onClick={copyToken} className="text-xs font-medium text-mobility-blue shrink-0">
            {copied ? "Copied!" : "Copy"}
          </button>
        </div>
      </div>

      {error && <p className="text-sm text-diversity-red">{error}</p>}

      {confirmingRemove ? (
        <div className="flex gap-2 mt-1">
          <Button variant="secondary" fullWidth onClick={() => setConfirmingRemove(false)} disabled={removing}>
            Cancel
          </Button>
          <Button variant="danger" fullWidth onClick={remove} disabled={removing}>
            {removing ? "Removing…" : "Confirm remove"}
          </Button>
        </div>
      ) : (
        <div className="flex gap-3 mt-1">
          <button onClick={onEdit} className="text-sm font-medium text-mobility-blue">
            Edit
          </button>
          <button onClick={() => setConfirmingRemove(true)} className="text-sm font-medium text-diversity-red">
            Remove
          </button>
        </div>
      )}
    </Card>
  );
}
