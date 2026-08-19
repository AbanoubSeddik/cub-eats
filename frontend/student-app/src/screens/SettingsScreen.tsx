import { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { useTheme } from "../context/ThemeContext";
import { api, ApiError } from "../lib/api";
import { ensurePushSubscription, getNotificationPermission, requestNotificationPermission, type NotificationPermissionState } from "../lib/push";
import type { StudentProfile } from "../lib/types";
import { Card, Switch } from "../components/ui";

type PrefKey = "order_status_notifications" | "promotional_notifications";
type BusyKey = PrefKey | "master";

export function SettingsScreen() {
  const { auth } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const [profile, setProfile] = useState<StudentProfile | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [permission, setPermission] = useState<NotificationPermissionState>(getNotificationPermission());
  const [busy, setBusy] = useState<Partial<Record<BusyKey, boolean>>>({});

  useEffect(() => {
    if (!auth) return;
    api
      .getStudentProfile(auth.token)
      .then(setProfile)
      .catch((err) => setError(err instanceof ApiError ? err.detail : "Couldn't load your settings."));
  }, [auth]);

  // RequireAuth guarantees `auth` is set for every route this screen is
  // reachable from — this narrows the type for auth.token below.
  if (!auth) return null;

  const blocked = permission === "denied" || permission === "unsupported";

  // Turning a category ON is the one path that can need a real browser
  // permission prompt + a real PushSubscription behind it — not just a DB
  // flag flip. Turning OFF never needs any of that, it's a plain PATCH.
  const applyPreferenceChange = async (key: BusyKey, values: Partial<Record<PrefKey, boolean>>, turningOn: boolean) => {
    setBusy((b) => ({ ...b, [key]: true }));
    setError(null);
    try {
      if (turningOn) {
        const result = await requestNotificationPermission();
        setPermission(result);
        if (result !== "granted") return;
        await ensurePushSubscription(auth.token);
      }
      const updated = await api.updateNotificationPreferences(auth.token, values);
      setProfile(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't update that setting. Try again.");
    } finally {
      setBusy((b) => ({ ...b, [key]: false }));
    }
  };

  const setCategory = (key: PrefKey, value: boolean) => applyPreferenceChange(key, { [key]: value }, value);

  const masterOn = profile ? profile.order_status_notifications && profile.promotional_notifications : false;
  const setMaster = (value: boolean) =>
    applyPreferenceChange("master", { order_status_notifications: value, promotional_notifications: value }, value);

  return (
    <div className="px-page py-page pb-8">
      <h1 className="text-title text-navy mb-4">Settings</h1>

      <Card className="mb-sm">
        <h2 className="text-label text-navy/50 mb-2">Appearance</h2>
        <div className="flex items-center justify-between">
          <p className="text-base text-navy">Dark mode</p>
          <Switch checked={theme === "dark"} onChange={toggleTheme} label="Dark mode" />
        </div>
      </Card>

      <Card>
        <h2 className="text-label text-navy/50 mb-2">Notifications</h2>

        {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

        {blocked && (
          <p className="text-sm text-navy/60 mb-3">
            {permission === "unsupported"
              ? "Notifications aren't supported here."
              : "Notifications are blocked for CUB Eats in your browser or device settings — enable them there to turn these on."}
          </p>
        )}

        {!profile && !error && <p className="text-sm text-navy/40 py-2">Loading…</p>}

        {profile && (
          <div className="divide-y divide-navy/10">
            <div className="flex items-center justify-between py-3">
              <div className="pr-4">
                <p className="text-base text-navy">All notifications</p>
                <p className="text-sm text-navy/50">Quick on/off for both categories below.</p>
              </div>
              <Switch checked={masterOn} onChange={setMaster} disabled={blocked || busy.master} label="All notifications" />
            </div>

            <div className="flex items-center justify-between py-3">
              <div className="pr-4">
                <p className="text-base text-navy">Order updates</p>
                <p className="text-sm text-navy/50">When your order is on its way.</p>
              </div>
              <Switch
                checked={profile.order_status_notifications}
                onChange={(v) => setCategory("order_status_notifications", v)}
                disabled={blocked || busy.order_status_notifications}
                label="Order updates"
              />
            </div>

            <div className="flex items-center justify-between py-3">
              <div className="pr-4">
                <p className="text-base text-navy">Restaurant offers &amp; alerts</p>
                <p className="text-sm text-navy/50">Rush-hour nudges and future deals from restaurants.</p>
              </div>
              <Switch
                checked={profile.promotional_notifications}
                onChange={(v) => setCategory("promotional_notifications", v)}
                disabled={blocked || busy.promotional_notifications}
                label="Restaurant offers & alerts"
              />
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
