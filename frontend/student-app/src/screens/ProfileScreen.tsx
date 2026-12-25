import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { api, ApiError } from "../lib/api";
import type { StudentProfile } from "../lib/types";
import { Button, Card, Input } from "../components/ui";

function shareText(code: string) {
  return `Use my CUB Eats referral code ${code} — we'll both get a free service fee on our next order!`;
}

export function ProfileScreen() {
  const { auth } = useAuth();
  const [profile, setProfile] = useState<StudentProfile | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  // Same "collected at signup, editable later here" name shown to
  // restaurants/drivers — see the OtpLogin name step and Student.name's
  // docstring on the backend.
  const [editingName, setEditingName] = useState(false);
  const [nameInput, setNameInput] = useState("");
  const [savingName, setSavingName] = useState(false);
  const [nameError, setNameError] = useState<string | null>(null);

  useEffect(() => {
    if (!auth) return;
    api
      .getStudentProfile(auth.token)
      .then(setProfile)
      .catch((err) => setError(err instanceof ApiError ? err.detail : "Couldn't load your profile."));
  }, [auth]);

  // RequireAuth guarantees `auth` is set for every route this screen is
  // reachable from — this narrows the type for auth.token above/below.
  if (!auth) return null;

  const startEditingName = () => {
    setNameInput(profile?.name ?? "");
    setNameError(null);
    setEditingName(true);
  };

  const saveName = async () => {
    const trimmed = nameInput.trim();
    if (!trimmed) {
      setNameError("Enter your name.");
      return;
    }
    setSavingName(true);
    setNameError(null);
    try {
      const updated = await api.updateStudentProfile(auth.token, { name: trimmed });
      setProfile(updated);
      setEditingName(false);
    } catch (err) {
      setNameError(err instanceof ApiError ? err.detail : "Couldn't save your name. Try again.");
    } finally {
      setSavingName(false);
    }
  };

  const share = async () => {
    if (!profile) return;
    const text = shareText(profile.referral_code);
    // navigator.share is the real native share sheet (Capacitor's WebView
    // supports it) — clipboard is the honest fallback in a plain browser
    // tab, not a silent no-op.
    if (navigator.share) {
      try {
        await navigator.share({ text });
      } catch {
        // user cancelled the share sheet — not an error
      }
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // clipboard permission denied — the code is already visible on
      // screen for the student to copy manually, nothing more to do
    }
  };

  return (
    <div className="px-page py-page pb-8">
      <h1 className="text-title text-navy mb-4">Your account</h1>

      {error && <p className="text-sm text-diversity-red">{error}</p>}
      {!profile && !error && <p className="text-sm text-navy/40 py-6 text-center">Loading…</p>}

      {profile && (
        <>
          <Card className="mb-sm">
            <h2 className="text-label text-navy/50 mb-1">Name</h2>
            {editingName ? (
              <>
                <Input value={nameInput} onChange={(e) => setNameInput(e.target.value)} placeholder="Your name" />
                {nameError && <p className="text-sm text-diversity-red mt-2">{nameError}</p>}
                <div className="flex gap-2 mt-3">
                  <Button variant="secondary" fullWidth onClick={() => setEditingName(false)} disabled={savingName}>
                    Cancel
                  </Button>
                  <Button variant="primary" fullWidth onClick={saveName} disabled={savingName}>
                    {savingName ? "Saving…" : "Save"}
                  </Button>
                </div>
              </>
            ) : (
              <div className="flex items-center justify-between">
                <p className="text-base text-navy">{profile.name ?? "Not set"}</p>
                <button onClick={startEditingName} className="min-h-11 min-w-11 px-2 -me-2 text-sm text-signal-ink font-semibold">
                  {profile.name ? "Edit" : "Add"}
                </button>
              </div>
            )}
          </Card>

          <Card className="mb-sm">
            <h2 className="text-label text-navy/50 mb-1">Phone number</h2>
            <p className="text-base text-navy">{profile.phone_number}</p>
          </Card>

          <Card className="mb-sm">
            <h2 className="text-label text-navy/50 mb-2">Your referral code</h2>
            <p className="text-display text-navy tracking-widest mb-3">{profile.referral_code}</p>
            <p className="text-sm text-navy/60 mb-3">
              Share it with a friend — when they place their first order, you both get a free service fee.
            </p>
            <Button variant="primary" fullWidth onClick={share}>
              {copied ? "Copied!" : "Share my code"}
            </Button>
          </Card>

          <Card className="mb-sm">
            <h2 className="text-label text-navy/50 mb-1">Free service fee credits</h2>
            <p className="text-display text-navy mb-1">{profile.free_service_fee_credits}</p>
            <p className="text-sm text-navy/60">
              {profile.free_service_fee_credits > 0
                ? "Applied automatically at checkout on your next order."
                : "Refer a friend to earn one."}
            </p>
          </Card>

          <Link to="/stats" className="block mb-sm">
            <Card className="flex items-center justify-between hover:bg-navy/5 transition-colors duration-150">
              <span className="text-base text-navy font-medium">Your stats</span>
              <span className="text-sm text-navy/40">Orders, favourites, habits</span>
            </Card>
          </Link>

          <Link to="/settings" className="block">
            <Card className="flex items-center justify-between hover:bg-navy/5 transition-colors duration-150">
              <span className="text-base text-navy font-medium">Settings</span>
              <span className="text-sm text-navy/40">Dark mode, notifications</span>
            </Card>
          </Link>
        </>
      )}
    </div>
  );
}
