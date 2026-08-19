import { useState } from "react";
import { api, ApiError } from "../lib/api";
import type { Driver } from "../lib/types";
import { Button, Card, Input } from "./ui";

interface Props {
  token: string;
  driver?: Driver; // undefined = create mode
  onSaved: (driver: Driver) => void;
  onCancel: () => void;
}

// Deliberately just a name field — is_active is toggled from DriverRow's
// own Switch (same split as MenuItemForm/MenuItemRow: the form only ever
// handles the fields you'd fill out when adding/renaming, not the routine
// on/off flip).
export function DriverForm({ token, driver, onSaved, onCancel }: Props) {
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
      setError(err instanceof ApiError ? err.detail : "Couldn't save this driver. Try again.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card className="mb-3">
      <h3 className="text-label text-navy/50 mb-2">{driver ? "Edit driver" : "New driver"}</h3>
      <Input placeholder="Driver name" value={name} onChange={(e) => setName(e.target.value)} className="mb-3" />
      {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}
      <div className="flex gap-2">
        <Button variant="secondary" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
        <Button onClick={save} disabled={saving || !valid}>
          {saving ? "Saving…" : "Save"}
        </Button>
      </div>
    </Card>
  );
}
