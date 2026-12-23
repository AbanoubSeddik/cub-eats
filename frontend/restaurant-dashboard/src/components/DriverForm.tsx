import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Driver, DriverWithLink } from "../lib/types";
import { Button, Card, Input } from "./ui";

interface Props {
  token: string;
  driver?: Driver; // undefined = create mode
  // Create mode receives the one-time login link too (DriverWithLink);
  // a rename only gets the plain roster entry back.
  onSaved: (driver: Driver | DriverWithLink) => void;
  onCancel: () => void;
}

// Deliberately just a name field — is_active is toggled from DriverRow's
// own Switch (same split as MenuItemForm/MenuItemRow: the form only ever
// handles the fields you'd fill out when adding/renaming, not the routine
// on/off flip).
export function DriverForm({ token, driver, onSaved, onCancel }: Props) {
  const { t } = useTranslation();
  const [name, setName] = useState(driver?.name ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const valid = name.trim().length > 0;

  const save = async () => {
    if (!valid) return;
    setSaving(true);
    setError(null);
    try {
      const saved = driver
        ? await api.updateDriver(token, driver.id, { name: name.trim() })
        : await api.createDriver(token, { name: name.trim() });
      onSaved(saved);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : t("driverForm.saveError"));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card className="mb-3">
      <h3 className="text-label text-navy/50 mb-2">{driver ? t("driverForm.editTitle") : t("driverForm.newTitle")}</h3>
      <Input placeholder={t("driverForm.namePlaceholder")} value={name} onChange={(e) => setName(e.target.value)} className="mb-3" />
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
