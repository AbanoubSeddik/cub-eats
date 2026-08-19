import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { api, ApiError } from "../lib/api";
import type { StudentProfile } from "../lib/types";
import { Button, Card } from "../components/ui";

function shareText(code: string) {
  return `Use my CUB Eats referral code ${code} — we'll both get a free service fee on our next order!`;
}

export function ProfileScreen() {
  const { auth } = useAuth();
  const [profile, setProfile] = useState<StudentProfile | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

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
